'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');
const fe = require('../scripts/final-encode.cjs');

const haveFfmpeg = spawnSync('ffmpeg', ['-version']).status === 0;

test('filter: landscape/portrait expressions and fps', () => {
  const f = fe.buildVideoFilter({ sar: 1 });
  assert.match(f, /if\(gt\(iw,ih\),-2,720\)/);
  assert.match(f, /if\(gt\(iw,ih\),720,-2\)/);
  assert.match(f, /fps=60/);
  assert.match(f, /out_color_matrix=bt709/);
  assert.doesNotMatch(f, /minterpolate/);
});

test('filter: non-square pixels are baked in first', () => {
  const f = fe.buildVideoFilter({ sar: 4 / 3 });
  assert.ok(f.startsWith("scale='trunc(iw*1.333333/2)*2':ih"));
});

test('args: cfr, no metadata, single re-encode, silent track when no audio', () => {
  const a = fe.buildFfmpegArgs({ sar: 1, hasAudio: true }, 'i.mp4', 'o.mp4');
  assert.ok(a.includes('-fps_mode') && a[a.indexOf('-fps_mode') + 1] === 'cfr');
  assert.ok(!a.includes('-vsync'));
  assert.equal(a[a.indexOf('-map_metadata') + 1], '-1');
  assert.equal(a[a.indexOf('-b:a') + 1], '192k');
  assert.equal(a[a.indexOf('-ac') + 1], '2');
  assert.equal(a[a.indexOf('-ar') + 1], '48000');
  assert.ok(!a.some(x => String(x).includes('anullsrc')));
  const b = fe.buildFfmpegArgs({ sar: 1, hasAudio: false }, 'i.mp4', 'o.mp4');
  assert.ok(b.some(x => String(x).startsWith('anullsrc')));
  assert.ok(b.includes('-shortest'));
});

test('verifyFinal rejects wrong output', () => {
  const bad = { streams: [
    { codec_type: 'video', codec_name: 'h264', profile: 'Main', width: 1920, height: 1080, pix_fmt: 'yuv420p', r_frame_rate: '30/1', avg_frame_rate: '30/1', start_time: '0.000000' },
    { codec_type: 'audio', codec_name: 'aac', profile: 'LC', channels: 2, sample_rate: '48000', start_time: '0.000000' }],
    format: { duration: '10.0' } };
  const r = fe.verifyFinal(bad, { fps: 30, duration: 10 });
  assert.equal(r.ok, false);
  assert.ok(r.problems.length >= 4);
});

function gen(file, { size, rate, dur = 3, audio = 'stereo' }) {
  const args = ['-nostdin', '-v', 'error', '-y', '-f', 'lavfi', '-i', `testsrc2=size=${size}:rate=${rate}:duration=${dur}`];
  if (audio) args.push('-f', 'lavfi', '-i', `sine=frequency=440:sample_rate=44100:duration=${dur}`);
  args.push('-c:v', 'libx264', '-pix_fmt', 'yuv420p');
  if (audio) args.push('-c:a', 'aac', '-ac', audio === 'mono' ? '1' : '2');
  args.push(file);
  const r = spawnSync('ffmpeg', args, { encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr);
}

const cases = [
  ['1080p portrait 30fps', { size: '1080x1920', rate: 30 }, [720, 1280]],
  ['720p portrait 24fps', { size: '720x1280', rate: 24 }, [720, 1280]],
  ['1080p landscape 60fps', { size: '1920x1080', rate: 60 }, [1280, 720]],
  ['1080p portrait 120fps (drop)', { size: '1080x1920', rate: 120, dur: 2 }, [720, 1280]],
  ['mono audio', { size: '720x1280', rate: 30, audio: 'mono' }, [720, 1280]],
  ['no audio', { size: '1080x1920', rate: 30, audio: null }, [720, 1280]],
];
for (const [name, opt, [w, h]] of cases) {
  test(`integration: ${name}`, { skip: !haveFfmpeg && 'ffmpeg not installed', timeout: 240000 }, () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'fe-'));
    const inp = path.join(dir, 'in.mp4'), out = path.join(dir, 'out.mp4');
    gen(inp, opt);
    const res = fe.finalEncode(inp, out, { log: () => {} });
    assert.equal(res.output.width, w);
    assert.equal(res.output.height, h);
    assert.equal(res.output.r_frame_rate, '60/1');
    assert.equal(res.output.avg_frame_rate, '60/1');
    assert.equal(res.output.pix_fmt, 'yuv420p');
    assert.equal(res.output.aprofile, 'LC');
    assert.equal(res.output.achannels, 2);
    // faststart: moov before mdat
    const buf = fs.readFileSync(out);
    assert.ok(buf.indexOf('moov') < buf.indexOf('mdat'));
    if (opt.audio === null) assert.ok(res.notes.some(n => /silent/.test(n)));
    if (opt.rate < 60) assert.ok(res.notes.some(n => /duplicated/.test(n)));
    if (opt.rate > 60) assert.ok(res.notes.some(n => /dropped/.test(n)));
  });
}
