# TikTok quality patch — branch status and operation

**Not live.** FFprobe and MediaInfo recognize the rewritten MP4 and AVC bytes/timestamps are unchanged, but the strict, unfiltered FFmpeg decode on the pinned runner cannot negotiate `LFE+LFE2` when the final four AAC samples change channel layout. The wrapper therefore emits a warning and uses the clean 720p60 export instead. `main` remains unchanged. The patch must not be enabled in production until it passes the compatibility gate with a genuinely patched artifact.

## Settings after deployment

- Set the repository Actions variable `TIKTOK_PATCH` to `off` to skip patching. `on` is the default when no switch is set. A manual production workflow dispatch can override the variable using the `tiktok_patch` input. `TIKTOK_PATCH_METHOD` selects a registered method; see [METHOD.md](../tools/tiktok_patch/METHOD.md). No posting credentials, caption handling or scheduling are changed.
- `dry_run: true` uses generated fixtures and cannot upload a release, send the callback, or post. It runs both settings and keeps the pre-patch and selected synthetic clips for two days. Real video files are not attached as debug artifacts on this public repository.
- The job summary reports input/output dimensions and fps, selected state (`on`, `off`, `fallback`), validation result or rejection reason, and final file bytes. `fallback` is not a patched test sample.
- When a compatible method has actually been deployed, submit the same source in two fresh jobs (not Retry, which can reuse an existing asset), once with `TIKTOK_PATCH=off` and once with `on`. Keep caption, account and other settings unchanged and confirm summaries show `off` and `on` rather than `fallback`. Compare TikTok's results only after both uploads have finished processing.

The patch is an interoperability experiment, not a guarantee of reduced compression or of no re-encode. TikTok and intermediary services can still re-encode or reject media, and their behavior can change without notice. No TikTok post was made to verify this branch.
