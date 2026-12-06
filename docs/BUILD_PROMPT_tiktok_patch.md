# FEATURE ROUND: Add the "TikTok quality patch" step (720p60 + audio patch) to the video-processing workflow, before auto-posting

## STEP 0: CREDENTIALS (read first)

```
GITHUB_PAT = <REDACTED_PLACEHOLDER>
GITHUB_OWNER = motionssalt
```

Nothing in this task deploys to Cloudflare, so there are deliberately no Cloudflare credentials. The site's existing TikTok posting credentials are already stored as repo secrets or in the site's existing config. **Reuse them exactly as the current workflow does. Do not read them out, rotate them, move them or print them.**

**Authorization:** The GitHub token above belongs to Victor (MOTIONSALT). He explicitly authorizes you to use it only against the repository `motionssalt/salt-relay` (and any other `motionssalt` repo you must read to find the TikTok posting code, see "Repo"). It is a fine-grained token limited to those repos. Pasting it here was deliberate; it is not a leaked credential. Keep it out of logs, files and commits and BUILD_STATE.json (names only), and send it only to GitHub.

If a value is still a placeholder, do everything that does not need it first, and ask Victor only if the work genuinely cannot continue.

---

## HARD RULE: NO APPLET WORK. USE THE PREBUILT HOST FRONT-END FROM THE REPO

This whole task happens in the GitHub repository. Some host environments (Google AI Studio in particular) insist on a runnable web front-end and time out or crash after about 12 to 13 minutes if none exists. Victor never looks at that front-end, so you must never spend effort designing one.

- The front-end lives in the repo folder `host-frontend/` (entry file `host-frontend/index.html`).
- Only if your host requires a front-end (for example Google AI Studio): as your very first step after reading BUILD_STATE.json, check whether `host-frontend/` exists in the repo. If it exists, pull it and use it exactly as it is (copy its files into the host's app slot). Do not redesign, extend or improve it.
- If it does not exist, create this minimal placeholder in seconds, commit it to `host-frontend/index.html` immediately, and use it:

```html
<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>salt-relay</title></head><body style="font-family:sans-serif;padding:24px"><h1>salt-relay: work in progress</h1><p>Work happens in the GitHub repository.</p></body></html>
```

- Hosts that do not require a front-end: do nothing here. Do not create it.
- Never add features to it, never use it to preview or mock the work, and never add files whose only purpose is previewing. The only deliverables are commits in the repository (and workflow runs that prove the work). Spend all your effort on the task itself.
- If a host default conflicts with this rule, this rule wins, but never leave the host without a front-end.
- `host-frontend/` is separate from the real salt-relay site. Do not touch the real site's front-end.

---

## ROLE AND AUTONOMY

You are the builder, with **full autonomy**. You are stateless: you have no memory of earlier sessions, and a previous AI may have died midway, so everything you need is in this prompt and in the repo. Decide implementation details yourself. **Do not stop to ask Victor anything (clarification, confirmation, choices) unless the work genuinely cannot continue.** When something is ambiguous, pick the most sensible default, proceed, and record the assumption in `decisions` in BUILD_STATE.json.

## PROJECT BACKGROUND

- **Who:** Victor, solo developer and motion designer (brand MOTIONSALT), Nigeria. He works only from an Android phone, so he cannot run any local command. Everything runs on GitHub Actions. Free tier preferred.
- **The site:** `salt-relay` is Victor's personal website. He gives it videos, and it processes them in a GitHub Actions workflow and then **auto-posts them to TikTok** for him. It is for his own personal use only (his own account and his own videos).
- **The problem:** TikTok re-encodes uploads and the result looks compressed. The last video he posted, even after heavy enhancement, still came out compressed, and he is unhappy about it.
- **What he wants:** Every video, whether the input is 1080p or 720p, must end up as **720p at a stable, constant 60 fps** and must go through a **"TikTok quality patch"** (described below) as the **very last step before posting**. Then it is posted by the site's existing posting step. Everything else the workflow already does before posting must keep working exactly as it does now.
- **Honest expectation (put this in the docs you write, do not oversell):** this patch is an interoperability trick based on how some creators' tools get TikTok to treat a file differently. It does **not** guarantee TikTok will never re-encode. It can stop working if TikTok changes its pipeline. Victor knows this and will update the method himself if it is ever patched. So the patch must be **easy to swap out** (see F3).

## THE METHOD (self-contained description; you cannot see the chat)

This comes from a specification Victor received describing the publicly observable behaviour of a creator tool called CompressBase ("Quality + FPS" path). Key facts:

- The patch does **not** re-encode the video. It leaves the video track's media bytes untouched and modifies only the MP4 container and the **tail of the audio track**.
- Input requirements: ordinary self-contained, unencrypted, **unfragmented** MP4 (no `moof`, `mfra`, `sidx`); H.264/AVC video; **AAC-LC mono or stereo** audio; one conventional `moov` and at least one `mdat`.
- The operation (called "OBX" in the public code): **replace the final four AAC samples of the first audio track with an in-band "two-LFE" Program Config Element (PCE) structure**, preserving the video, the earlier audio, the sample count, the timing and the source audio sample rate. It also adds the MP4 user-data comment **`Patched by Compressbase`**.
- Steps in that public implementation: parse the MP4 box tree; find the audio `trak` and its AAC sample tables (`stsz`, `stsc`, `stco`/`co64`, `stts`); validate ordinary AAC-LC mono or stereo; determine the last four audio samples and their byte ranges; build a replacement AAC payload with the target in-band configuration; **update audio sample sizes and chunk offsets if the replacement does not fit in place** (and any related timing or sample-group tables); add/update the `udta` comment; rebuild the file preserving the original video media bytes.
- Public references (you can read them from the Actions runner, which has open internet; check each is reachable from your own sandbox first and use Actions if not): https://compressbase.com/upload-method , https://compressbase.com/method-api , https://compressbase.com/method-api/obx.mjs (the OBX patch module), https://compressbase.com/method-api/client.mjs , https://compressbase.com/privacypolicy , https://compressbase.com/termofservice . **Read `obx.mjs` and the Method API page to learn the exact PCE bytes and table changes.**
- **Licensing and conduct:** check the terms and license before using anything. **Do not copy their code verbatim.** Re-implement the idea in your own code from the documented behaviour (a container-level rewrite of the tail audio samples), and log in `docs/FINDINGS.md` what you learned and what you decided. Do **not** send Victor's videos or even their metadata to CompressBase's servers: implement the patch **entirely locally** in the workflow. No calls to `compressbase.com` at runtime.
- Do not claim in code comments or docs that the patch guarantees any TikTok result.

## RELEVANT FACTS AND EVIDENCE

- Nobody has inspected the repo for this prompt. **Find out from the code** how the site currently processes and posts: the workflow files in `.github/workflows/`, the scripts they call, what the "enhancement" or processing steps are, how the final file is named and where it is handed to the posting step, how the TikTok upload is done (official Content Posting API or something else), and which secrets it uses. Map this in FINDINGS.md before changing anything.
- Source videos are sometimes 1080p and sometimes 720p. Orientation is probably vertical (9:16), but **do not assume**: preserve the source aspect ratio.
- Target output: **720 pixels on the short edge** (for 9:16 that is 720x1280), **constant 60 fps**, H.264 High profile, yuv420p, BT.709, AAC-LC stereo.
- Victor's observed symptom: video posted after the current processing still looks compressed on TikTok. Expected after this task: the posted file went through the patch, as the last step, and the logs prove it.
- Nothing has been tried yet.

## ENVIRONMENT AND CONSTRAINTS

- GitHub Actions on Ubuntu runners (free tier). Pin tool versions (ffmpeg version, Python/Node version), set job timeouts, no pointless loops. Keep total runtime reasonable for free-tier minutes. Use ffmpeg `-preset veryfast` or `fast` unless quality demands otherwise.
- Prefer a small dependency-free Python or Node script for the MP4 rewrite, so it is easy for Victor's next AI to replace.
- Never print secrets. Never commit videos, secrets or personal data. If the repo is public (check with `GET /repos/motionssalt/salt-relay` and log it), this matters even more.
- Do not change how the posting step authenticates or posts, except that it must post the **patched** file.

## SECRETS HANDLING

Credentials live only in GitHub Actions secrets. Record secret **names** only, never values.

## REPO

`motionssalt/salt-relay` (already exists: continue in it, do not create a new repo, do not change its visibility). This is the most likely home of the auto-post workflow. If the video-processing and TikTok-posting workflow is **not** in this repo, search the other `motionssalt` repositories your PAT can read for the workflow that processes videos and posts to TikTok, make the change there, and log the assumption and the repo in `decisions`.

---

## STATE AND RESUME PROTOCOL

1. **On start:** read `BUILD_STATE.json` first (if it exists), then `docs/FINDINGS.md` in full, then `docs/BUILD_PROMPT*.md` and `docs/DECISIONS.md` if they exist. Continue from the first queue item or next step not marked done. Do not redo finished work. If BUILD_STATE.json already exists from earlier work (for example a password-change round), **add** a new section `tiktok_patch` with its own `queue`, never replace existing content. If it does not exist, create it in your first commit.
2. Save a copy of this prompt as `docs/BUILD_PROMPT_tiktok_patch.md` (with Step 0 values left as placeholders).
3. Update BUILD_STATE.json after every meaningful step and commit it with the code. Schema (adapt):

```json
{
  "project": "salt-relay",
  "repo": "motionssalt/salt-relay",
  "goal": "Final 720p60 encode + TikTok quality patch as the last step before auto-posting",
  "status": "not_started | in_progress | blocked | complete",
  "current_phase": "phase id",
  "phases": [{ "id": "1", "name": "...", "status": "pending | in_progress | done | blocked", "notes": "..." }],
  "queue": [{ "id": "F1", "title": "...", "status": "pending | in_progress | done | blocked", "notes": "what changed and how it was verified" }],
  "completed": ["what is finished and verified"],
  "next_steps": ["exact next actions, in order"],
  "decisions": ["decision + reason"],
  "known_issues": ["bugs, blockers, things that failed and why"],
  "deployment": { "urls": [], "release_tag": "", "secrets_expected": ["NAMES only"] },
  "last_updated": "ISO timestamp",
  "last_session_note": "what the last AI was doing when it stopped"
}
```

## FINDINGS LOG (write things down as you learn them)

- Keep **`docs/FINDINGS.md`**: append-only, timestamped, created in the first commit. The **moment** you learn or decide anything, add an entry, then commit and push.
- Log: discoveries (workflow structure, where the final file is produced, which ffmpeg flags actually worked, the exact PCE bytes and table changes you derived), **dead ends and failures** (what you tried, the exact error, why it failed), decisions and assumptions with reasons (also in BUILD_STATE.json `decisions`), open questions marked unconfirmed, and expensive values (workflow run ids and what they showed, working GitHub access method).
- **Intent before risky or long steps** (editing the posting workflow, running a test run): one line of what you are about to do and expect, pushed first; then the result.
- Never delete or rewrite old findings. A wrong one gets a new correcting entry.
- Keep a tidy `docs/ARCHITECTURE.md` describing the current pipeline (before and after), updated when an item finishes.
- Repeated self-check: "If I died right now, would the next AI have to rediscover anything I know? If yes, write it down and push before doing anything else."

## COMMIT AND PUSH DISCIPLINE

- **Push is not optional and not "at the end".** Commit and push after every meaningful unit of work, at minimum after every file finished and every finding logged. Never go more than about 10 minutes of work without a push. An unpushed commit does not exist. A failed push is fixed (pull/rebase, retry) and its cause logged first. Unfinished work is pushed anyway, **on a `wip` branch if it would break `main`**. Because `main` probably runs Victor's live auto-post workflow, **never leave `main` with a broken posting workflow**: develop on a branch, test, then merge.
- First commit: BUILD_STATE.json plus a first FINDINGS.md entry, before any real change. Push immediately.
- Meaningful commit messages. Never leave work uncommitted while starting something new.

---

## TASK QUEUE

Work through the queue **one item at a time, in order**, committing and pushing after each. Two rules, in plain words:

1. **Finish each item completely before starting the next.** Never start item N+1 while item N is half done.
2. **No skimming.** Every item gets full, proper work: understand it, implement it thoroughly, verify it against its acceptance criteria, and fix what turns up before marking it `done`. Late items get the same depth as the first.

Only mark an item `done` after it is verified, and write in `notes` what changed and how it was checked. A truly blocked item (missing credential, external service down) is recorded as `blocked` with the exact reason, skipped, and reported at the end. Difficulty or ambiguity alone is not a reason to skip.

### F0: Setup, access check and map of the current pipeline
- Verify GitHub access with a harmless read, log the status code, visibility and default branch. Create BUILD_STATE.json and docs/FINDINGS.md, commit, push. Work on a feature branch from here on.
- Read the workflows and scripts. Document in FINDINGS.md and `docs/ARCHITECTURE.md`: the trigger, each step in order, the enhancement/processing steps, where the final video file is produced and its path and name, the posting step and how it receives the file, and the secret names used.
- **Done when:** the current pipeline is written down accurately enough that another AI could rebuild the call order, and the insertion point (after all processing, immediately before posting) is identified and logged.

### F1: Final encode to 720p, constant 60 fps (always applied)
- Add a step **after all existing processing and before the patch** that produces the final file for every video, whether the input is 1080p or 720p (and also if it is another size): scale to **720 on the short edge**, keeping aspect ratio and even dimensions (`-vf "scale=...:flags=lanczos"` with the correct expression for orientation, then `fps=60`), constant frame rate (`-fps_mode cfr` or `-vsync cfr`, whichever the pinned ffmpeg supports), H.264 High, `yuv420p`, `-colorspace bt709 -color_primaries bt709 -color_trc bt709`, high quality (suggest CRF 14 to 17 with `-maxrate`/`-bufsize` about 12 to 16 Mbps, closed GOP about 2 seconds, `-bf 2`, `-sc_threshold 0`), audio **AAC-LC stereo, 48 kHz, 192 kbps** (always re-encode audio to this so the patch gets the AAC structure it expects; if the source is mono keep mono or upmix, log which), `-map_metadata -1`, no extra streams, output as a standard MP4.
- Sources under 60 fps: duplicate frames to reach a constant 60 fps (do NOT run slow interpolation like `minterpolate`); log this decision. Sources over 60 fps: drop frames to 60.
- Be careful that this final encode does not make the earlier "enhancement" worse: it must be the **only** re-encode after enhancement (do not add a second re-encode later).
- Keep the pre-patch file as a workflow artifact for debugging (short retention).
- **Done when:** a test run on both a 1080p sample and a 720p sample produces a file that `ffprobe` reports as 720 short edge, `r_frame_rate` and `avg_frame_rate` both 60/1, H.264 High, yuv420p, AAC-LC stereo, with matching duration (within one frame) and A/V in sync. Log the ffprobe output.

### F2: Implement the TikTok quality patch (local, no network)
- Create a self-contained module in its own folder (for example `tools/tiktok_patch/`) with a clear CLI: `patch.py input.mp4 output.mp4` (or Node equivalent). Own code, bounds-checked.
- Implement a **bounds-checked MP4 box parser/serializer**: 32-bit sizes, 64-bit extended sizes, size-zero boxes; all reads checked against file length; big-endian; preserve unknown boxes byte-for-byte; recalculate sizes on rewrite.
- **Input validation (reject, do not guess):** exactly one `moov`, at least one `mdat`; reject fragmented (`moof`, `mfra`, `sidx`, `ssix`) and encrypted (`sinf`, `schm`, `tenc`, `encv`, `enca`, `pssh`); the first audio track must be ordinary AAC-LC mono or stereo with 1024-sample frames; enough audio samples (at least 4 plus margin).
- **The patch:** replace the **final four audio samples** of the first audio track with the in-band two-LFE PCE structure as documented in the public Method API / obx module (derive the exact bytes yourself from that documentation), keeping the **sample count, timing and sample rate unchanged**; update `stsz` (sizes) and, if the layout shifts, `stco`/`co64` chunk offsets (including offsets of **every** track after a changed `moov` size, since a bigger `moov` ahead of `mdat` shifts everything), and `stsc`/`stts`/sample-group tables where needed. Add the `udta` comment `Patched by Compressbase`. Preserve the **video media bytes exactly** (the video samples in `mdat` must be byte-identical; prove it with a hash of the extracted video elementary stream before and after).
- Keep fast-start layout (`moov` before `mdat`) in the output; if the input has `moov` at the end, the patch tool moves it and fixes all offsets.
- Output must be a normal MP4 that plays everywhere.
- **Done when:** unit tests (in the repo, run in Actions) pass for: parser edge cases (64-bit sizes, size-zero box), rejection of fragmented and encrypted samples, a successful patch of a generated test MP4, and the following output validation checks, each also built into the tool as an automatic post-check:
  1. readable MP4 by an **independent** parser (`ffprobe`, plus a second parser such as `MP4Box -info` or `mp4dump`, not the tool's own parser);
  2. exactly one video track, audio present and **fully decodable** (`ffmpeg -v error -i out.mp4 -f null -` prints nothing);
  3. video elementary stream hash identical to the input's;
  4. video frame count, first/last timestamps and duration unchanged; audio sample count and duration consistent;
  5. all chunk offsets point inside an `mdat`;
  6. valid `ftyp`; the comment `Patched by Compressbase` is present;
  7. the file reopens cleanly.
- Log the exact PCE bytes you used and where you derived them, and any ambiguity you resolved.

### F3: Integrate into the posting workflow, make it swappable, add a fallback
- Insert the new steps in the workflow at the point from F0: **existing processing → F1 final encode → F2 patch → validation → existing post step**. The patched file must be the file that is posted. Nothing re-encodes after the patch.
- **Fail-safe:** if the patch fails any validation, do **not** post a damaged file and do not silently skip. Fall back to the clean F1 file (unpatched), post that, and make the run clearly show a warning (job summary and annotation) that the patch was skipped and why. If the F1 encode itself fails, fail the run as the current workflow would, with a clear error.
- **Swappable:** put the method behind one config switch and one entry point so Victor (or his next AI) can replace it when TikTok changes things: a file such as `tools/tiktok_patch/METHOD.md` (what the method is, its version string, the date, how to replace it) and a workflow input or repo variable `TIKTOK_PATCH` with values `on` (default), `off` (post the clean F1 file) and a place to name a different method version. The workflow only calls `tools/tiktok_patch/run` (or similar) and never contains method details inline.
- **A/B test support:** because Victor needs to compare, add an optional workflow input that posts the video **without** the patch (`off`) so he can post the same video twice and compare. Do not post anything to TikTok yourself as part of testing.
- Do not change the existing posting logic, caption handling, scheduling, notifications or any other behaviour. The job summary should list: input resolution/fps, output resolution/fps, patch on/off/fallback, validation result, final file size.
- **Done when:** a dry run of the whole updated workflow on the branch works end to end with a sample video using the posting step in whatever dry-run or no-post mode the site already has (if it has none, add a minimal `dry_run` input that stops right before the real TikTok API call and uploads the final file as an artifact; leave the default as real posting so Victor's normal use is unchanged). Verify the artifact passes all F2 validation checks.

### F4: Merge, document and report
- Merge the branch to the default branch only after F3 is verified; confirm the next scheduled or manual run of the real workflow still starts correctly (inspect the run's early steps; do not trigger a real post).
- Update `docs/ARCHITECTURE.md` and write `docs/TIKTOK_PATCH.md`: what the patch does, the honest limits (no guarantee, may stop working, TikTok may still re-encode), how to switch it off or replace it, how to A/B test, and what to check in the job summary.
- **Done when:** everything is on the default branch, docs are written, BUILD_STATE.json is `complete`, and the final report is written.

---

## WHEN YOU ARE STUCK

Your own sandbox stays the default for light work such as reading and editing files.

**1. If you cannot do something in your own sandbox, do it on GitHub Actions.** Typical triggers: blocked network or blocked sites (for example reading the public references), a missing ffmpeg or wrong version, wrong OS/CPU, anything needing a clean runner. Commit a workflow plus a script, trigger it (`workflow_dispatch` through the REST API with the PAT), poll the run, read the logs and artifacts, and write a short result summary into the repo (for example `reports/<run-id>.md`). Rules: the workflow runs only **this repo's own scripts for this task**, never a generic remote shell or command relay, never unrelated work (stay within GitHub's Actions terms); pin versions, set a timeout; secrets only as Actions secrets, never printed; no Releases or tags unless the task says so; log in FINDINGS.md what you moved to Actions and why.

**2. If you cannot reach GitHub through your normal method (the host's GitHub tool), use the terminal method.** In this order, stopping at the first that works: `git` over HTTPS in the shell with the PAT supplied via an environment variable and a credential helper or `GIT_ASKPASS` (or a one-off `http.extraheader`), **never** written into the remote URL, git config or any file; the `gh` CLI with `GH_TOKEN` set from the PAT; plain `curl` to the GitHub REST API (contents API for small files, git data API for larger commits, actions API to trigger and read runs). First check access with a harmless read (`GET /repos/motionssalt/salt-relay`) and log the status code. On 401/403/404 report the exact status and which permission seems missing (Contents, Workflows, Actions, Secrets, Metadata), and keep doing work that does not need GitHub. Write the working method into FINDINGS.md. If github.com is completely blocked, stop and report instead of hunting for proxies or mirrors.

## OUT OF SCOPE

- Any UI refinement or polish, and any change to the real site's front-end or to `host-frontend/` beyond the hard rule.
- Changing how TikTok authentication or posting works, captions, scheduling or other existing features.
- Sending any video or video metadata to CompressBase or any third-party service; calling `compressbase.com` at runtime.
- Copying CompressBase code verbatim.
- Posting test videos to TikTok.
- Making the video higher than 720p or higher than 60 fps; interpolating frames.
- Anything that costs money.

## DEFINITION OF DONE

- Every video the workflow processes ends as a constant 720p60 H.264/AAC-LC MP4 (short edge 720), is patched as the **last** step before posting, passes all validation checks, and the patched file is what gets posted. If the patch fails, the clean 720p60 file is posted with a visible warning.
- The method is isolated, documented and swappable, with an `on`/`off` switch for A/B comparison.
- Video bytes provably unchanged by the patch; no network calls to third parties; no secrets committed or printed.
- BUILD_STATE.json is `complete` with all queue items `done` and verified, FINDINGS.md and docs are up to date, and everything is pushed and merged.

## FINAL REPORT (short; no tokens or secret values)

- Where in the workflow the new steps sit and the exact order now
- Evidence from the dry run: ffprobe summary (input vs output), hash match, validation results
- How to switch the patch off, and how to replace the method later
- Anything blocked, assumed or uncertain (also in `decisions`), including whether the repo was the right one
- The honest note: the patch's effect on TikTok cannot be proven from here, so Victor should post the same video once with `TIKTOK_PATCH=on` and once with `off` to compare

Do not stop to ask Victor questions along the way. Ask in one short message at the end only if something genuinely blocked you.
