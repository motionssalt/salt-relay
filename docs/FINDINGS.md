# FINDINGS (append-only)

## 2026-12-06T12:49:28Z fix_round_1 F0
- GitHub access: REST + git over HTTPS with one-off http.extraheader (token never written to disk/remote URL). GET /repos/motionssalt/salt-relay -> 200. Repo is PUBLIC, default branch main.
- Token can read Actions secrets and workflows (HTTP 200).
- Sandbox cannot reach api.cloudflare.com (blocked) -> Cloudflare work must run in GitHub Actions.

## 2026-12-06T12:49:28Z fix_round_1 F1 discovery
- Login: POST /api/auth/login in worker/index.ts -> verifyPassword(). Accepts Worker secret DASHBOARD_PASSWORD_HASH (format pbkdf2:iterations:saltHex:hashHex, sha256, 32 bytes) first; falls back to plaintext Worker secret DASHBOARD_PASSWORD.
- Session tokens are HMAC-signed with SESSION_SECRET, else the hash, else a key derived from the plaintext password. Rotating SESSION_SECRET invalidates old sessions.
- Worker: salt-relay-api (wrangler.jsonc). Live: https://salt-relay-api.motionssalt.workers.dev ; Pages: https://salt-relay.pages.dev (from BUILD_STATE). Cloudflare is involved, so the two CF credentials are used.
- Repo has no plaintext password in code (.env.example has placeholder only).
- Intent: add workflow that sets Worker secrets via Cloudflare API (values from Actions secrets), then verify via curl.
