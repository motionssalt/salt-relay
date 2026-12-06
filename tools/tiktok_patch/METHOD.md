# TikTok quality patch: method

- **Active method id:** `obx-v1` (version string `obx-v1`, written 2026-12-06)
- **What it is:** an offline MP4 container rewrite. Video media bytes are untouched. The last four AAC samples of the first audio track are replaced by an in-band two-LFE Program Config Element, and the MP4 comment `Patched by Compressbase` is added. Implemented independently in `patcher.py` / `aac.py` from ISO/IEC 14496-3 plus the publicly observable behaviour of CompressBase's Method API. No CompressBase code or service is used, nothing is sent anywhere, no network at runtime.
- **No guarantee:** this is an interoperability trick. TikTok may still re-encode, may stop treating the file differently at any time, and the effect cannot be proven from this repo. Compare real posts with `TIKTOK_PATCH=on` and `off`.
- **Known side effect (inherent to the method):** the last ~85 ms of audio become silence, and a plain `ffmpeg -v error -i out.mp4 -f null -` stops at those frames ("channel layout LFE+LFE2 is not supported"). Video decode and audio decode through `-af channelmap=map=0` are clean. See `docs/TIKTOK_PATCH.md`.

## Switch

| Setting | Effect |
|---|---|
| `TIKTOK_PATCH=on` (default) | patch, validate, post the patched file; on any validation failure fall back to the clean file with a warning |
| `TIKTOK_PATCH=off` | post the clean 720p60 file (use for A/B comparison) |
| `TIKTOK_PATCH_METHOD=<id>` | pick a registered method (see `METHODS` in `run.cjs`) |

Precedence: workflow input `tiktok_patch` > repo variable `TIKTOK_PATCH` > `on`. Same for `tiktok_patch_method` / `TIKTOK_PATCH_METHOD`.

## How to replace the method

1. Add a script that takes `input.mp4 output.mp4`, exits non-zero on any rejection or failed validation, leaves no output file on failure, and prints one JSON object (with `status`, and `validation`).
2. Register it in `METHODS` in `tools/tiktok_patch/run.cjs` (`{ cmd, args(input, output, report) }`).
3. Set `TIKTOK_PATCH_METHOD` to the new id. The workflow only calls `run.cjs`; nothing else changes.
4. Run the `dry_run` workflow input and check the job summary shows `on`, not `fallback`.
