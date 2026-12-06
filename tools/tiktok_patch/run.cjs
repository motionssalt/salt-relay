'use strict';
/**
 * Single entry point the pipeline calls. Method details live behind METHODS, not in the workflow.
 *
 *   const { applyPatch } = require('../../tools/tiktok_patch/run.cjs');
 *   const r = applyPatch(cleanFile, patchedCandidatePath, { mode, method });
 *   // r.state: 'on' | 'off' | 'fallback' ; r.file: the file that must be posted
 *
 * Never throws and never returns a file that failed validation. No network access.
 */
const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const DEFAULT_METHOD = 'obx-v1';
const METHODS = {
  'obx-v1': {
    cmd: 'python3',
    args: (input, output, report) => [path.join(__dirname, 'patch.py'), input, output, '--report', report],
  },
};

function normaliseMode(v) {
  const s = String(v == null ? '' : v).trim().toLowerCase();
  return s === 'off' || s === 'false' || s === '0' ? 'off' : 'on';
}

function applyPatch(cleanFile, candidateFile, opts = {}) {
  const mode = normaliseMode(opts.mode);
  const method = String(opts.method || DEFAULT_METHOD).trim() || DEFAULT_METHOD;
  const base = { mode, method, file: cleanFile, patched: false, reason: null, report: null };
  if (mode === 'off') return { ...base, state: 'off', reason: 'TIKTOK_PATCH=off (clean file posted by choice)' };
  const m = METHODS[method];
  if (!m) return { ...base, state: 'fallback', reason: `unknown patch method '${method}'` };

  const reportFile = candidateFile + '.report.json';
  try {
    if (fs.existsSync(candidateFile)) fs.rmSync(candidateFile);
    const r = spawnSync(m.cmd, m.args(cleanFile, candidateFile, reportFile), { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, timeout: 10 * 60 * 1000 });
    let report = null;
    try { report = JSON.parse(fs.readFileSync(reportFile, 'utf8')); } catch (_) { /* report is best effort */ }
    const ok = !r.error && r.status === 0 && report && report.status === 'patched'
      && report.validation && report.validation.ok === true && fs.existsSync(candidateFile) && fs.statSync(candidateFile).size > 0;
    if (ok) return { ...base, state: 'on', patched: true, file: candidateFile, report };
    const why = r.error ? `could not run: ${r.error.message}`
      : (report && report.error) ? report.error
      : `exit ${r.status}: ${String(r.stderr || r.stdout || '').trim().slice(-300)}`;
    if (fs.existsSync(candidateFile)) fs.rmSync(candidateFile);
    return { ...base, state: 'fallback', reason: why, report };
  } catch (e) {
    try { if (fs.existsSync(candidateFile)) fs.rmSync(candidateFile); } catch (_) { /* ignore */ }
    return { ...base, state: 'fallback', reason: `unexpected error: ${e.message}` };
  }
}

module.exports = { applyPatch, METHODS, DEFAULT_METHOD, normaliseMode };

if (require.main === module) {
  const [, , input, output, mode, method] = process.argv;
  if (!input || !output) { console.error('usage: node run.cjs clean.mp4 patched-candidate.mp4 [on|off] [method]'); process.exit(2); }
  const r = applyPatch(input, output, { mode, method });
  console.log(JSON.stringify({ state: r.state, file: r.file, reason: r.reason }, null, 2));
}
