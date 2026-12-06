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

## 2026-12-06T12:50:01Z F1 intent
- Added scripts/set-dashboard-password.cjs + .github/workflows/set-dashboard-password.yml (workflow_dispatch). Actions secrets set (names only): CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, NEW_DASHBOARD_PASSWORD. Plan: run in mode=hash (PBKDF2 100000 iter); if the live Worker errors (free-tier CPU limit) fall back to mode=plain (Worker secret, encrypted at rest, never in repo).

## 2026-12-06T12:54:43Z F1/F2 result
- set-dashboard-password run 47651484937: success (mode=hash). Job logs not downloadable from sandbox (redirect host blocked), so verification ran in Actions and committed a report.
- verify-login run 47651828596: 8/8 PASS on live Worker (see reports/verify-login-47651828596.md). PBKDF2 100000 iterations fine on free tier.
- Old password value unknown, so not tested directly; old hash/plaintext secrets were replaced/removed and SESSION_SECRET rotated.
- Repo is public; no password or token committed. Actions secrets (names): CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, NEW_DASHBOARD_PASSWORD.
- host-frontend/ not created: this host does not require a front-end.

## 2026-12-06T15:17:03Z TikTok patch F0 access
- Authenticated GitHub REST GET returned HTTP 200: public repo, default branch main. Public HTTPS clone succeeded. Develop on a feature branch; no frontend required. Findings append-only.

## 2026-12-06T15:17:23Z TikTok patch F0 pipeline map
- Confirmed the runner encodes and uploads to a release, then sends a signed callback. The Worker, not GitHub Actions, publishes via Zernio. No separate enhancement currently exists. See [ARCHITECTURE.md](ARCHITECTURE.md).
- Git push with in-memory HTTPS auth worked. Existing Worker dry-run is downstream of a public release. Use a synthetic Actions dry-run with no release, callback or publication to avoid publishing test data.
- Intent F1: replace the single FFmpeg video encode, preserving the image and release/callback paths.

## 2026-12-06T15:17:46Z TikTok patch F1 local verification
- FFprobe (FFmpeg 6.1.1): 1080×1920 24 fps → 720×1280 60/1 CFR; 1280×720 75 fps → same dimensions 60/1 CFR. Both video durations 1.000s, AAC-LC stereo 48 kHz audio 1.002s (2 ms difference); both H.264 High yuv420p BT.709. Frame duplication/drop only. Mono is upmixed; sources without audio are supplied bounded stereo silence.
- Intent F2: implement an independent local sample-table rewrite. CompressBase Method API documents the four-sample edit; the module exposes the data format but no license notice. Terms reviewed; no code imported or copied, and no runtime access.

## 2026-12-06T15:19:53Z TikTok patch F2 compatibility blocker
- Derived 48 kHz PCE: a09800400128006400000350000038 (AAC-LC, frequency index 3, tags 2 and 5, then END); original mdat bytes are copied, the last four sample entries redirect to a fresh mdat, and all track offsets are rebuilt as co64. Timing/sample-group indices are unchanged.
- Fixed a one-bit PCE header alignment bug (initial decode_pce overread). Corrected file parses with FFprobe and MediaInfo and preserves video hash/timing; channelmap diagnostic decodes it. The required ordinary unfiltered FFmpeg decode rejects LFE+LFE2 on Ubuntu 6.1.1 and BtbN n8.1.4. Strict validation is not waived. Six local tests pass, including no candidate promotion on rejection.
- Intent F3: wire fail-safe selection and run an isolated synthetic Actions dry run; no releases, callback, or posts in that mode. No promotion to main without a compatible patched result.

## 2026-12-06T15:21:17Z F3 branch integration
- Pinned FFmpeg 8.1.4 initially omitted transfer/primaries despite CLI output flags; explicit setparams fixed FFprobe reporting. Both synthetic fixture dry runs passed locally (on → clean fallback with warning; off → clean by choice). Verified selected SHA-256, duration within one video frame, and silent unfiltered decode for the clean outputs.
- Intent: run the same matrix and unit tests on GitHub Actions. The feature-branch push event cannot run the live job; synthetic test sources are generated in Actions.

## 2026-12-06T15:23:23Z F3/F4 verification and stop condition
- Actions run [47666475267](https://github.com/motionssalt/salt-relay/actions/runs/47666475267) succeeded: seven tests, on/fallback and off dry-run jobs, real release/callback/post job skipped. Both artifacts were retrieved and independently rechecked. See [report](../reports/tiktok-patch-47666475267.md) for hashes, formats, and exact output states.
- On and off selected full files were byte-identical. Both actual rewrite candidates preserved AVC and packet timing, but failed the required ordinary decode with LFE+LFE2. Known blocker is not waived; branch retained, main unchanged, no scheduling/credentials/config/deploy changes.
