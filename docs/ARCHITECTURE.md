# Architecture: media pipeline

## Before this round
1. Worker (Cloudflare) creates a job, dispatches `.github/workflows/process-media.yml` (workflow_dispatch).
2. Workflow installs a pinned static ffmpeg and runs `scripts/process-media-runner.cjs`.
3. Runner: expand sources (Drive/direct) -> download -> ffprobe -> ONE ffmpeg transcode (libx264 crf 22, max width 1080, aac 128k, faststart) -> upload to rotating GitHub release `media-NNN` (verified) -> HMAC-signed callback to the Worker.
4. Worker receives the callback and posts to TikTok (and other networks) through the Zernio API using the release asset URL (`server/zernio.ts`, `worker/index.ts`). Posting, captions, scheduling are NOT in the workflow.

## After this round (in progress, updated as items finish)
Runner order per video: download -> ffprobe -> **F1 final encode (720 short edge, constant 60 fps, H.264 High, AAC-LC stereo 48 kHz)** -> **F2/F3 TikTok quality patch + validation (tools/tiktok_patch/run)** -> release upload -> callback -> Worker posts the uploaded (patched) file.
The final encode is the only re-encode. The patch never touches video bytes.
