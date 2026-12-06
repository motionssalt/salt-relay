'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { encode } = require('./encode.cjs');

const METHODS = { 'obx-v1': ['python3', path.join(__dirname, 'patch.py')] };
function warning(text) {
  console.warn(`::warning title=TikTok patch fallback::${text.replace(/%/g, '%25').replace(/\r/g, '%0D').replace(/\n/g, '%0A')}`);
}
function prepare(input, final, source, options = {}) {
  const mode = options.mode || process.env.TIKTOK_PATCH || 'on';
  const method = options.method || process.env.TIKTOK_PATCH_METHOD || 'obx-v1';
  const clean = `${final}.pre.mp4`;
  const { input: original, video, audio } = encode(input, clean, source);
  let selected = 'off';
  let validation = 'clean encode verified; patch disabled';
  let diagnostics;
  if (mode !== 'off') {
    try {
      if (mode !== 'on' || !Object.hasOwn(METHODS, method)) throw new Error('Unknown patch mode or method');
      const [exe, script] = METHODS[method];
      const result = spawnSync(exe, [script, clean, final], { encoding: 'utf8', timeout: 300_000 });
      if (result.error) throw result.error;
      const errors = (result.stderr || '').trim();
      if (result.status !== 0) throw new Error(errors || `Patch exit status ${result.status ?? 'unknown'}`);
      diagnostics = JSON.parse(result.stdout);
      if (diagnostics.validation !== 'passed' || !fs.statSync(final).size) throw new Error('Missing validation record or empty patched file');
      selected = 'on';
      validation = `passed; ${diagnostics.video_hash}`;
    } catch (error) {
      diagnostics = undefined;
      selected = 'fallback';
      validation = String(error.message).replace(/\s+/g, ' ').slice(0, 550);
      warning(validation);
    }
  }
  // Preserve the verified clean file in synthetic dry runs only.
  if (selected !== 'on') {
    if (options.keepClean) fs.copyFileSync(clean, final);
    else fs.renameSync(clean, final);
  } else if (!options.keepClean) fs.unlinkSync(clean);
  const summary = {
    input: `${original.width}x${original.height} @ ${original.avg_frame_rate}`,
    output: `${video.width}x${video.height} @ ${video.avg_frame_rate}`,
    videoDuration: Number(video.duration), audioDuration: Number(audio.duration),
    patch: selected, method: Object.hasOwn(METHODS, method) ? method : 'unknown', validation,
    finalBytes: fs.statSync(final).size, diagnostics
  };
  console.log(`[Final video] ${JSON.stringify(summary)}`);
  if (process.env.GITHUB_STEP_SUMMARY) {
    const text = JSON.stringify(summary, null, 2).replace(/</g, '\\u003c').replace(/`/g, '\\u0060');
    fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, `\n### Final video: ${selected}\n\n\`\`\`json\n${text}\n\`\`\`\n`);
  }
  return { video, audio, summary };
}
module.exports = { prepare };
