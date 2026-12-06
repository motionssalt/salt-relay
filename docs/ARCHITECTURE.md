# Architecture: media pipeline

## Before this round
1. Worker (Cloudflare) creates a job, dispatches `.github/workflows/process-media.yml` (workflow_dispatch).
2. Workflow installs a pinned static ffmpeg and runs `scripts/process-media-runner.cjs`.
3. Runner: expand sources (Drive/direct) -> download -> ffprobe -> ONE ffmpeg transcode (libx264 crf 22, max width 1080, aac 128k, faststart) -> upload to rotating GitHub release `media-NNN` (verified) -> HMAC-signed callback to the Worker.
4. Worker receives the callback and posts to TikTok (and other networks) through the Zernio API using the release asset URL (`server/zernio.ts`, `worker/index.ts`). Posting, captions, scheduling are NOT in the workflow.

## After this round (live on main)
Runner order per video: download -> ffprobe -> **final encode** (`scripts/final-encode.cjs`: 720 short edge, constant 60 fps, H.264 High, AAC-LC stereo 48 kHz 192k; the ONLY re-encode) -> **TikTok quality patch** (`tools/tiktok_patch/run.cjs` -> `patch.py`, container-level, video bytes untouched, 7 validation checks) -> release upload -> signed callback -> Worker posts the uploaded file via Zernio (posting code unchanged).

- Switch: workflow input `tiktok_patch` > repo variable `TIKTOK_PATCH` > `on`. Values `on` / `off`. Method id: `tiktok_patch_method` / `TIKTOK_PATCH_METHOD` (default `obx-v1`).
- Fail-safe: any rejected input or failed validation -> the clean final-encode file is uploaded and posted, with a `::warning` annotation and a `fallback` row in the job summary. If the final encode itself fails the item fails exactly as before.
- Dry run: workflow input `dry_run=true` generates two synthetic fixtures (1080x1920 @24 fps, 720x1280 @30 fps), runs the same per-item code, skips the release upload, the callback and posting, verifies the artifacts independently (`tools/tiktok_patch/verify_dryrun.py`), commits `reports/dryrun-<run>.md` (non-main refs only) and uploads `dryrun-out` (2 days). Default stays a real run.
- Callback payload (width/height/duration of the source probe, file_size of the posted file) is unchianged.
