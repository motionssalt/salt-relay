'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { spawn, execFileSync } = require('node:child_process');
const { createHash } = require('node:crypto');
const { probe } = require('./encode.cjs');
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'salt-fixtures-'));
const sizes = ['1080x1920', '1280x720'];
const rates = [24, 75];
const mode = process.env.TIKTOK_PATCH || 'on';
const id = `patch-dry-${process.env.GITHUB_RUN_ID || process.pid}-${process.env.GITHUB_RUN_ATTEMPT || 1}-${mode}`;
const work = path.join('/tmp', 'salt-relay', id);
const results = process.argv[2];
const sha = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const ff = args => execFileSync('ffmpeg', ['-nostdin', '-v', 'error', ...args]);
const videoHash = file => ff(['-i', file, '-map', '0:v', '-c', 'copy', '-bsf:v', 'h264_mp4toannexb', '-f', 'hash', '-hash', 'sha256', '-']).toString().trim();

async function test() {
  for (const [i, size] of sizes.entries()) {
    ff(['-f', 'lavfi', '-i', `testsrc2=s=${size}:r=${rates[i]}:d=1`, '-f', 'lavfi', '-i', 'sine=r=48000:d=1',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', path.join(root, `${i}.mp4`)]);
  }
  const server = http.createServer((req, res) => {
    if (req.url !== '/0.mp4' && req.url !== '/1.mp4') return res.writeHead(404).end();
    const file = path.join(root, req.url.slice(1));
    res.writeHead(200, { 'Content-Type': 'video/mp4', 'Content-Length': fs.statSync(file).size });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const base = `http://127.0.0.1:${server.address().port}`;
    const env = { ...process.env, SALT_DRY_RUN: '1', JOB_ID: id, TIKTOK_PATCH: mode,
      MEDIA_JSON: JSON.stringify(sizes.map((_, i) => `${base}/${i}.mp4`)),
      GITHUB_TOKEN: '', GITHUB_PAT: '', CALLBACK_SECRET: '', CALLBACK_URL: '' };
    await new Promise((resolve, reject) => {
      const child = spawn(process.execPath, [path.join(__dirname, '../../scripts/process-media-runner.cjs')], { env, stdio: 'inherit' });
      child.once('error', reject);
      child.once('exit', code => code === 0 ? resolve() : reject(new Error(`Dry-run runner exit: ${code}`)));
    });
    const handoff = JSON.parse(fs.readFileSync(path.join(work, 'handoff.json')));
    assert.equal(handoff.length, 2);
    const report = [];
    fs.mkdirSync(results, { recursive: true });
    for (const [i, item] of handoff.entries()) {
      const final = path.join(work, item.filename);
      const pre = `${final}.pre.mp4`;
      const { streams: [v, a], format } = probe(final);
      const source = probe(path.join(root, `${i}.mp4`)).streams[0];
      assert.equal(item.status, 'processed');
      assert.equal(item.sha256, sha(final));
      assert.equal(item.file_size, fs.statSync(final).size);
      assert.deepEqual([v.width, v.height], i === 0 ? [720, 1280] : [1280, 720]);
      assert.deepEqual([v.avg_frame_rate, v.r_frame_rate, v.profile, v.pix_fmt], ['60/1','60/1','High','yuv420p']);
      assert.deepEqual([a.profile, a.channels, a.sample_rate], ['LC', 2, '48000']);
      assert.ok(Math.abs(Number(v.duration)-Number(source.duration)) <= 1/60);
      assert.ok(Math.abs(Number(v.duration)-Number(a.duration)) <= 1/60);
      const patched = format.tags?.comment === 'Patched by Compressbase';
      if (mode === 'off' || process.env.EXPECT_LFE_REJECTION === '1') assert.equal(patched, false);
      if (!patched) assert.equal(sha(pre), sha(final));
      assert.equal(videoHash(pre), videoHash(final));
      ff(['-xerror', '-i', final, '-f', 'null', '-']);
      report.push({ input: `${source.width}x${source.height} @ ${source.avg_frame_rate}`, output: `${v.width}x${v.height} @ ${v.avg_frame_rate}`,
        videoDuration: v.duration, audioDuration: a.duration, patch: patched ? 'on' : mode === 'off' ? 'off' : 'fallback',
        videoHash: videoHash(final), fileHash: item.sha256, bytes: item.file_size });
      fs.copyFileSync(final, path.join(results, `fixture-${i}-selected.mp4`));
      fs.copyFileSync(pre, path.join(results, `fixture-${i}-pre.mp4`));
    }
    fs.writeFileSync(path.join(results,'report.json'), JSON.stringify(report,null,2));
    console.log(JSON.stringify(report,null,2));
  } finally {
    server.close();
    fs.rmSync(root,{ recursive: true, force: true });
    fs.rmSync(work,{ recursive: true, force: true });
  }
}
test().catch(error => { console.error(error); process.exitCode = 1; });
