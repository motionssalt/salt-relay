// Live login regression check. Password comes from the NEW_DASHBOARD_PASSWORD Actions secret; never printed.
const fs = require('fs');
const BASE = process.env.SITE_URL || 'https://salt-relay-api.motionssalt.workers.dev';
const PW = process.env.NEW_DASHBOARD_PASSWORD;
const out = []; let failed = 0;
const rec = (name, ok, detail) => { if (!ok) failed++; out.push(`- ${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' (' + detail + ')' : ''}`); console.log(out[out.length - 1]); };
const j = async (path, opt = {}) => { const r = await fetch(BASE + path, opt); let b = {}; try { b = await r.json(); } catch {} return { s: r.status, b }; };
(async () => {
  const post = (pw) => j('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: pw }) });
  const good = await post(PW);
  rec('new password logs in', good.s === 200 && !!good.b.token, 'HTTP ' + good.s);
  const tok = good.b.token || '';
  const bad = await post(PW + 'x_wrong');
  rec('wrong password rejected', bad.s === 401, 'HTTP ' + bad.s);
  const stale = await j('/api/auth/check', { headers: { Authorization: 'Bearer eyJzdWIiOiJvcGVyYXRvciJ9.forgedsignature' } });
  rec('forged/stale token not authenticated', stale.b.authenticated === false, 'HTTP ' + stale.s);
  const noTok = await j('/api/capabilities');
  rec('protected route without token rejected', noTok.s === 401, 'HTTP ' + noTok.s);
  const chk = await j('/api/auth/check', { headers: { Authorization: 'Bearer ' + tok } });
  rec('fresh token authenticated', chk.b.authenticated === true, 'HTTP ' + chk.s);
  const cap = await j('/api/capabilities', { headers: { Authorization: 'Bearer ' + tok } });
  rec('authenticated route works', cap.s === 200, 'HTTP ' + cap.s);
  const up = await j('/api/jobs', { method: 'POST', headers: { Authorization: 'Bearer ' + tok, 'Content-Type': 'application/json' }, body: '{}' });
  rec('authenticated job create reaches validation (not 401/5xx)', up.s >= 400 && up.s < 500 && up.s !== 401, 'HTTP ' + up.s);
  const again = await post(PW); // resets failed-attempt counter
  rec('login still works after wrong attempt', again.s === 200, 'HTTP ' + again.s);
  const id = process.env.GITHUB_RUN_ID || 'local';
  fs.mkdirSync('reports', { recursive: true });
  fs.writeFileSync(`reports/verify-login-${id}.md`, `# Login verification run ${id}\n\nSite: ${BASE}\n\n${out.join('\n')}\n\nResult: ${failed ? 'FAILED' : 'ALL PASSED'}\n`);
  process.exit(failed ? 1 : 0);
})();
