# Media pipeline

## Baseline

1. `worker/index.ts` dispatches `process-media.yml` on `main` for due jobs and retries requiring new processing. Retries can also reuse already-verified release assets without dispatching. The workflow uses `workflow_dispatch`, checks out the requested ref, sets up Node and FFmpeg, then invokes `scripts/process-media-runner.cjs`.
2. The runner expands public Drive sources, downloads each item, probes it with FFprobe, and either encodes H.264/AAC MP4 (width at most 1080, CRF 22, fast-start) or optimizes a still to JPEG. No separate enhancement stage exists. Work files use `${JOB_ID}_video_${i}.mp4` or `${JOB_ID}_image_${i}.jpg`.
3. The runner uploads to a rotating GitHub Release and verifies asset size and SHA-256. It sends a signed `media-processed` callback. The Worker records media rows and calls `executePublicationStep`, which verifies assets and builds their public proxy URLs. Zernio receives those URLs and publishes to configured destinations including TikTok. There is no TikTok API call in Actions. The existing Worker dry-run does not call Zernio.
4. Actions uses the built-in `GITHUB_TOKEN` and `CALLBACK_SECRET` (existing dispatch input is the fallback). The Worker uses `GITHUB_PAT` to dispatch/read GitHub, `CALLBACK_SECRET` to verify callbacks and `ENCRYPTION_KEY` to access stored Zernio API keys; keys and destination accounts are not changed by this work.

The insertion point is before the release upload in the runner. That upload is the last point where the shared media bytes can be changed without touching the Worker; downstream systems may still re-encode.
