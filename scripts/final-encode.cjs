'use strict';
/**
 * Final encode: every video leaves the pipeline as constant 720p60 H.264 / AAC-LC stereo MP4.
 *
 * This is the ONLY re-encode in the pipeline. The TikTok quality patch that runs after it
 * (tools/tiktok_patch) never touches video bytes.
 *
 * Library use:  const { finalEncode } = require('./final-encode.cjs')
 * CLI use:      node scripts/final-encode.cjs input.mp4 output.mp4   (prints a JSON summary)
 */
const { spawnSync } = require('child_process');
const fs = require('fs');

const TARGET = Object.freeze({
  shortEdge: 720,
  fps: 60,
  crf: 16,            // within the requested 14..17 range
  maxrate: '14M',     // requested ~12..16 Mbps
  bufsize: '28M',
  gop: 120,           // ~2 s at 60 fps
  level: '4.1',       // 1280x720@60 fits level 4.1
  audioBitrate: '192k',
  audioRate: 48000,
  audioChannels: 2,
  preset: 'fast',
});

function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, ...opts });
  if (r.error) throw new Error(`${cmd} failed to start: ${r.error.message}`);
  return r;
}

function probeFile(file) {
  const r = run('ffprobe', ['-v', 'error', '-print_format', 'json', '-show_format', '-show_streams', file]);
  if (r.status !== 0) throw new Error(`ffprobe failed (exit ${r.status}): ${(r.stderr || '').slice(0, 400)}`);
  return JSON.parse(r.stdout);
}

function parseRate(s) {
  if (!s || typeof s !== 'string' || !s.includes('/')) return 0;
  const [n, d] = s.split('/').map(Number);
  return d ? n / d : 0;
}

function parseRatio(s) {
  if (!s || typeof s !== 'string' || !/^\d+:\d+$/.test(s)) return 1;
  const [n, d] = s.split(':').map(Number);
  return n > 0 && d > 0 ? n / d : 1;
}

function rotationOf(v) {
  const sd = (v.side_data_list || []).find(x => x && x.rotation !== undefined);
  const raw = sd ? Number(sd.rotation) : Number((v.tags && v.tags.rotate) || 0);
  return Number.isFinite(raw) ? ((raw % 360) + 360) % 360 : 0;
}

/** Reduce an ffprobe result to the facts the encoder and the summary need. */
function describe(probe) {
  const streams = probe.streams || [];
  const v = streams.find(s => s.codec_type === 'video' && !(s.disposition && s.disposition.attached_pic));
  const a = streams.find(s => s.codec_type === 'audio');
  if (!v) throw new Error('No video stream found');
  const rot = rotationOf(v);
  const swap = rot === 90 || rot === 270;
  const w = Number(v.width), h = Number(v.height);
  const fps = parseRate(v.avg_frame_rate) || parseRate(v.r_frame_rate);
  return {
    width: swap ? h : w,
    height: swap ? w : h,
    codedWidth: w,
    codedHeight: h,
    rotation: rot,
    sar: parseRatio(v.sample_aspect_ratio),
    fps,
    r_frame_rate: v.r_frame_rate,
    avg_frame_rate: v.avg_frame_rate,
    vcodec: v.codec_name,
    profile: v.profile,
    pix_fmt: v.pix_fmt,
    duration: parseFloat(probe.format && probe.format.duration) || parseFloat(v.duration) || 0,
    hasAudio: Boolean(a),
    acodec: a ? a.codec_name : null,
    aprofile: a ? a.profile : null,
    achannels: a ? Number(a.channels) : 0,
    asample_rate: a ? Number(a.sample_rate) : 0,
  };
}

/** Video filter chain. Order: fix pixel aspect -> scale short edge to 720 -> colour -> constant 60 fps. */
function buildVideoFilter(info) {
  const f = [];
  if (Math.abs(info.sar - 1) > 0.001) {
    // Bake a non-square pixel aspect ratio into the pixels so the display shape is preserved.
    f.push(`scale='trunc(iw*${info.sar.toFixed(6)}/2)*2':ih`);
  }
  // Landscape: height 720. Portrait or square: width 720. The other edge follows the aspect ratio, kept even (-2).
  f.push(`scale=w='if(gt(iw,ih),-2,${TARGET.shortEdge})':h='if(gt(iw,ih),${TARGET.shortEdge},-2)':flags=lanczos+accurate_rnd+full_chroma_int:out_color_matrix=bt709:out_range=tv`);
  f.push('setsar=1');
  // Sources below 60 fps get duplicated frames, sources above get dropped frames. No interpolation.
  f.push(`fps=${TARGET.fps}:round=near`);
  f.push('format=yuv420p');
  return f.join(',');
}

/** Full ffmpeg argument list (no shell, no quoting problems). */
function buildFfmpegArgs(info, input, output) {
  const args = ['-nostdin', '-hide_banner', '-y', '-loglevel', 'warning', '-stats', '-stats_period', '5', '-i', input];
  if (!info.hasAudio) {
    // The TikTok patch needs an AAC track, so a silent stereo track is added when the source has none.
    args.push('-f', 'lavfi', '-i', `anullsrc=r=${TARGET.audioRate}:cl=stereo`);
  }
  args.push('-map', '0:v:0', '-map', info.hasAudio ? '0:a:0' : '1:a:0');
  args.push('-sn', '-dn', '-map_metadata', '-1', '-map_chapters', '-1');
  args.push('-vf', buildVideoFilter(info));
  args.push(
    '-c:v', 'libx264', '-preset', TARGET.preset, '-profile:v', 'high', '-level:v', TARGET.level,
    '-crf', String(TARGET.crf), '-maxrate', TARGET.maxrate, '-bufsize', TARGET.bufsize,
    '-g', String(TARGET.gop), '-keyint_min', String(TARGET.gop), '-bf', '2', '-sc_threshold', '0',
    '-x264-params', 'open-gop=0',
    '-pix_fmt', 'yuv420p',
    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
    '-r', String(TARGET.fps), '-fps_mode', 'cfr',
  );
  args.push(
    '-af', `aresample=${TARGET.audioRate}:async=1:first_pts=0`,
    '-c:a', 'aac', '-profile:a', 'aac_low', '-b:a', TARGET.audioBitrate,
    '-ar', String(TARGET.audioRate), '-ac', String(TARGET.audioChannels),
  );
  if (!info.hasAudio) args.push('-shortest');
  args.push('-movflags', '+faststart', '-f', 'mp4', output);
  return args;
}

/**
 * Check the encoded file against the target. Returns {ok, problems, summary}.
 * "Within one frame" for duration means one frame of the input plus one AAC frame (21.3 ms) of codec padding.
 */
function verifyFinal(outProbe, inInfo) {
  const out = describe(outProbe);
  const problems = [];
  const shortEdge = Math.min(out.width, out.height);
  if (shortEdge !== TARGET.shortEdge) problems.push(`short edge is ${shortEdge}, expected ${TARGET.shortEdge}`);
  if (out.width % 2 || out.height % 2) problems.push(`dimensions ${out.width}x${out.height} are not even`);
  if (out.r_frame_rate !== '60/1') problems.push(`r_frame_rate is ${out.r_frame_rate}, expected 60/1`);
  if (out.avg_frame_rate !== '60/1') problems.push(`avg_frame_rate is ${out.avg_frame_rate}, expected 60/1`);
  if (out.vcodec !== 'h264') problems.push(`video codec is ${out.vcodec}, expected h264`);
  if (out.profile !== 'High') problems.push(`video profile is ${out.profile}, expected High`);
  if (out.pix_fmt !== 'yuv420p') problems.push(`pix_fmt is ${out.pix_fmt}, expected yuv420p`);
  if (out.acodec !== 'aac') problems.push(`audio codec is ${out.acodec}, expected aac`);
  if (out.aprofile !== 'LC') problems.push(`audio profile is ${out.aprofile}, expected LC`);
  if (out.achannels !== 2) problems.push(`audio channels ${out.achannels}, expected 2`);
  if (out.asample_rate !== TARGET.audioRate) problems.push(`audio rate ${out.asample_rate}, expected ${TARGET.audioRate}`);
  if (out.rotation !== 0) problems.push(`output carries rotation ${out.rotation}`);

  const tol = 1 / Math.min(inInfo.fps || TARGET.fps, TARGET.fps) + 1024 / TARGET.audioRate;
  const dDiff = Math.abs(out.duration - inInfo.duration);
  if (inInfo.duration > 0 && dDiff > tol) problems.push(`duration differs by ${dDiff.toFixed(3)} s (tolerance ${tol.toFixed(3)} s)`);

  // Audio/video start alignment (container level): within 3 AAC frames.
  const vs = (outProbe.streams || []).find(s => s.codec_type === 'video');
  const as = (outProbe.streams || []).find(s => s.codec_type === 'audio');
  const startGap = Math.abs((parseFloat(vs && vs.start_time) || 0) - (parseFloat(as && as.start_time) || 0));
  if (startGap > 3 * 1024 / TARGET.audioRate) problems.push(`audio/video start offset ${startGap.toFixed(3)} s`);
  return { ok: problems.length === 0, problems, summary: { ...out, startGap, durationDiff: dDiff, tolerance: tol } };
}

function finalEncode(input, output, { log = console.log } = {}) {
  const inInfo = describe(probeFile(input));
  const notes = [];
  if (inInfo.fps && inInfo.fps < TARGET.fps - 0.01) notes.push(`source ${inInfo.fps.toFixed(3)} fps < 60: frames duplicated to constant 60 (no interpolation)`);
  if (inInfo.fps > TARGET.fps + 0.01) notes.push(`source ${inInfo.fps.toFixed(3)} fps > 60: frames dropped to 60`);
  if (!inInfo.hasAudio) notes.push('source has no audio: silent stereo AAC track added (the patch needs an AAC track)');
  else if (inInfo.achannels === 1) notes.push('source audio is mono: upmixed to stereo');
  if (Math.min(inInfo.width, inInfo.height) < TARGET.shortEdge) notes.push(`source short edge ${Math.min(inInfo.width, inInfo.height)} < 720: upscaled with lanczos`);
  log(`[FinalEncode] input ${inInfo.width}x${inInfo.height} @ ${inInfo.fps.toFixed(3)} fps, ${inInfo.vcodec}/${inInfo.acodec || 'no audio'}, ${inInfo.duration.toFixed(3)} s`);
  notes.forEach(n => log(`[FinalEncode] note: ${n}`));

  const args = buildFfmpegArgs(inInfo, input, output);
  const r = spawnSync('ffmpeg', args, { stdio: 'inherit' });
  if (r.error) throw new Error(`ffmpeg failed to start: ${r.error.message}`);
  if (r.status !== 0) throw new Error(`Final encode failed: ffmpeg exited with ${r.status}`);
  if (!fs.existsSync(output) || fs.statSync(output).size === 0) throw new Error('Final encode produced no output file');

  const outProbe = probeFile(output);
  const check = verifyFinal(outProbe, inInfo);
  log(`[FinalEncode] output ${check.summary.width}x${check.summary.height} r=${check.summary.r_frame_rate} avg=${check.summary.avg_frame_rate} ${check.summary.vcodec}/${check.summary.profile}/${check.summary.pix_fmt} + ${check.summary.acodec}/${check.summary.aprofile} ${check.summary.achannels}ch ${check.summary.asample_rate} Hz, ${check.summary.duration.toFixed(3)} s`);
  if (!check.ok) throw new Error(`Final encode verification failed: ${check.problems.join('; ')}`);
  log('[FinalEncode] verification passed');
  return { input: inInfo, output: check.summary, notes, bytes: fs.statSync(output).size };
}

module.exports = { TARGET, probeFile, describe, buildVideoFilter, buildFfmpegArgs, verifyFinal, finalEncode };

if (require.main === module) {
  const [, , input, output] = process.argv;
  if (!input || !output) { console.error('usage: node scripts/final-encode.cjs input.mp4 output.mp4'); process.exit(2); }
  try { console.log(JSON.stringify(finalEncode(input, output), null, 2)); }
  catch (e) { console.error(`ERROR: ${e.message}`); process.exit(1); }
}
