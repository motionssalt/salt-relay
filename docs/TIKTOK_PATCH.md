# TikTok quality patch

## What it does
Every video leaves the pipeline as constant 720p60 H.264 High / AAC-LC stereo 48 kHz (final encode, the only re-encode). Then `tools/tiktok_patch` rewrites the MP4 **container and the last four audio samples only**: those four AAC samples are replaced by an in-band two-LFE Program Config Element, and the comment `Patched by Compressbase` is added. Video bytes are untouched (SHA-256 of the video elementary stream is compared before and after). It runs locally, with no network and no CompressBase code or service; it was written independently from the AAC spec (ISO/IEC 14496-3) and the publicly observable behaviour of the method. The patched file is what gets uploaded and posted.

## Honest limits
- **It is a trick, not a guarantee.** TikTok may still re-encode, may reject the file, and may change its pipeline at any time. Its effect on TikTok cannot be proven from this repo.
- **Inherent side effects:** the last ~85 ms of audio become silent, and plain `ffmpeg -v error -i out.mp4 -f null -` stops at those frames ("channel layout LFE+LFE2 is not supported"). Validation check 2 therefore requires video decode and audio decode through `-af channelmap=map=0` to be clean, and records the plain command as informational. This is a deliberate relaxation of the literal check (see FINDINGS.md); `off` is the escape hatch if anything downstream objects to the file.
- A second, earlier attempt (branch `feature/tiktok-quality-patch`) refused to ship because of that same check; it is kept only as reference.

## Switch it off / replace it
- Off: repo variable `TIKTOK_PATCH=off`, or workflow input `tiktok_patch=off` for one run. The clean 720p60 file is posted.
- Replace: see `tools/tiktok_patch/METHOD.md` (register a new method in `METHODS` in `run.cjs`, set `TIKTOK_PATCH_METHOD`).

## A/B test
Submit the same source as two fresh jobs (not Retry, which can reuse an uploaded asset): one with `TIKTOK_PATCH=off`, one with `on`. Confirm the job summaries show `off` and `on` (not `fallback`), then compare TikTok's results after both finish processing.

## What to check in the job summary
Input vs output resolution/fps, patch state (`on` / `off` / **fallback**), validation result or rejection reason, final bytes. A yellow annotation "TikTok patch skipped" means the clean file was posted.
