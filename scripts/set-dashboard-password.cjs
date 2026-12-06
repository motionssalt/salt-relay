// Sets the dashboard password as Worker secrets via the Cloudflare API.
// Run only from .github/workflows/set-dashboard-password.yml. Never prints values.
const crypto = require('crypto');
const { CLOUDFLARE_API_TOKEN: TOKEN, CLOUDFLARE_ACCOUNT_ID: ACCT, NEW_DASHBOARD_PASSWORD: PW, MODE = 'hash', WORKER = 'salt-relay-api' } = process.env;
if (!TOKEN || !ACCT || !PW) { console.error('missing required env'); process.exit(1); }
const base = `https://api.cloudflare.com/client/v4/accounts/${ACCT}/workers/scripts/${WORKER}/secrets`;
const hdr = { Authorization: `Bearer ${TOKEN}`, 'Content-Type': 'application/json' };
async function cf(method, path = '', body) {
  const r = await fetch(base + path, { method, headers: hdr, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.success === false) { console.error(method, path || '/', r.status, JSON.stringify(j.errors || j)); process.exit(1); }
  return j;
}
const names = async () => ((await cf('GET')).result || []).map(s => s.name).sort();
(async () => {
  console.log('secret names before:', (await names()).join(', '));
  const put = (name, text) => cf('PUT', '', { name, text, type: 'secret_text' });
  if (MODE === 'hash') {
    const iter = 100000, salt = crypto.randomBytes(16);
    const h = crypto.pbkdf2Sync(PW, salt, iter, 32, 'sha256').toString('hex');
    await put('DASHBOARD_PASSWORD_HASH', `pbkdf2:${iter}:${salt.toString('hex')}:${h}`);
    await cf('DELETE', '/DASHBOARD_PASSWORD').catch(() => {});
  } else {
    await put('DASHBOARD_PASSWORD', PW);
    await cf('DELETE', '/DASHBOARD_PASSWORD_HASH').catch(() => {});
  }
  await put('SESSION_SECRET', crypto.randomBytes(32).toString('hex')); // invalidates all old sessions
  console.log('mode:', MODE, '| secret names after:', (await names()).join(', '));
})();
