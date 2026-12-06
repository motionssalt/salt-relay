'use strict';
const { execFileSync } = require('node:child_process');

function probe(file) {
  return JSON.parse(execFileSync('ffprobe', ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', file]));
}
function encode(input, output, source = probe(input)) {
  const video = source.streams.find(s => s.codec_type === 'video' && !s.disposition?.attached_pic);
  const audio = source.streams.find(s => s.codec_type === 'audio');
  if (!video) throw new Error('Final encode: no video stream');
  // Normalize display aspect ratio (including anamorphic input) to square pixels.
  const landscape = 'gte(iw*sar,ih)';
  const vf = `scale=w='if(${landscape},round(360*iw*sar/ih)*2,720)':h='if(${landscape},720,round(360*ih/(iw*sar))*2)':flags=lanczos:out_color_matrix=bt709,setsar=1,fps=60,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709`;
  execFileSync('ffmpeg', ['-nostdin', '-y', '-hide_banner', '-loglevel', 'error', '-i', input,
    ...(audio ? [] : ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']),
    '-map', `0:${video.index}`, '-map', audio ? `0:${audio.index}` : '1:a:0',
    '-vf', vf, '-fps_mode', 'cfr', '-c:v', 'libx264', '-profile:v', 'high', '-preset', 'veryfast',
    '-pix_fmt', 'yuv420p', '-crf', '16', '-maxrate', '14M', '-bufsize', '16M',
    '-g', '120', '-flags', '+cgop', '-bf', '2', '-sc_threshold', '0',
    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
    '-c:a', 'aac', '-profile:a', 'aac_low', '-ar', '48000', '-ac', '2', '-b:a', '192k',
    ...(audio ? [] : ['-shortest']), '-map_metadata', '-1', '-map_chapters', '-1',
    '-movflags', '+faststart', output], { stdio: 'inherit' });
  const result = probe(output);
  const [v, a] = result.streams;
  if (result.streams.length !== 2 || !v || !a || Math.min(v.width, v.height) !== 720 ||
      v.width % 2 || v.height % 2 || v.r_frame_rate !== '60/1' || v.avg_frame_rate !== '60/1' ||
      v.codec_name !== 'h264' || v.profile !== 'High' || v.pix_fmt !== 'yuv420p' ||
      [v.color_space, v.color_primaries, v.color_transfer].some(x => x !== 'bt709') ||
      a.codec_name !== 'aac' || a.profile !== 'LC' || a.channels !== 2 || a.sample_rate !== '48000') {
    throw new Error('Final encode: output does not match 720p60 H.264/AAC-LC contract');
  }
  return { input: video, video: v, audio: a };
}
module.exports = { encode, probe };
if (require.main === module) console.log(JSON.stringify(encode(process.argv[2], process.argv[3])));
