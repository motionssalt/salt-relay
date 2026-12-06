# FIX ROUND 1: Change the login password of the salt-relay site

## STEP 0: CREDENTIALS (read first)

```
GITHUB_PAT = <placeholder>
CLOUDFLARE_API_TOKEN  = <placeholder>
CLOUDFLARE_ACCOUNT_ID = <placeholder>
NEW_PASSWORD = <placeholder>
```

Cloudflare lines are included because the password may live in a Worker secret, a D1 row or a KV entry, or the site may need a redeploy. If, after reading the code, nothing touches Cloudflare, ignore those two lines and note that in `docs/FINDINGS.md`.

**Authorization:** The GitHub token above belongs to Victor (MOTIONSALT). He explicitly authorizes you to use it only against the repository `motionssalt/salt-relay`. It is a fine-grained token limited to that repo. Pasting it here was deliberate; it is not a leaked credential. Keep it out of logs, files, commits and BUILD_STATE.json (names only), and send it only to GitHub. The same goes for the Cloudflare token: use it only for this site's own resources.

Use these to push to the repo and, if needed, update the secret and redeploy. Store secrets only as GitHub Actions or Cloudflare secrets. If a value is still a placeholder, do everything that does not need it first and ask Victor only if the work genuinely cannot continue.

**NEW_PASSWORD handling:** it is the value Victor will type to log in. Never commit it in plaintext, never write it into BUILD_STATE.json, FINDINGS.md, logs, commit messages or the final report. Store it the same way the site already stores its password (hash or secret). If the site currently keeps a plaintext password in the code, move it into a secret or a hash as part of this fix (see item F1).

---

## HARD RULE: NO APPLET WORK. USE THE PREBUILT HOST FRONT-END FROM THE REPO

This whole task happens in the GitHub repository. Some host environments (Google AI Studio in particular) insist on a runnable web front-end and time out or crash after about 12 to 13 minutes if none exists. Victor never looks at that front-end (he checks the real site and GitHub), so you must never spend effort designing one.

- The front-end lives in the repo folder `host-frontend/` (entry file `host-frontend/index.html`).
- Only if your host requires a front-end (for example Google AI Studio): as your very first step after reading BUILD_STATE.json, check whether `host-frontend/` exists in the repo. If it exists, pull it and use it exactly as it is (copy its files into the host's app slot). Do not redesign, extend or improve it.
- If it does not exist, create this minimal placeholder in seconds, commit it to `host-frontend/index.html` immediately, and use it (every later session then pulls it instead of creating one):

```html
<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>salt-relay</title></head><body style="font-family:sans-serif;padding:24px"><h1>salt-relay: work in progress</h1><p>Work happens in the GitHub repository. Releases are on the repo's Releases page.</p></body></html>
```

- Hosts that do not require a front-end: do nothing here. Do not create it.
- Never add features to it, never use it to preview or mock the work, and never add other files whose only purpose is previewing. The only deliverables are commits in the repository and the real deployment. Spend all your effort on the task itself.
- If a host default conflicts with this rule, this rule wins, but never leave the host without a front-end.
- `host-frontend/` is separate from the real salt-relay site. Do not touch the real site's front-end except where the password check needs a change.

---

## ROLE AND AUTONOMY

You are the builder. You have **full autonomy**. You are stateless: you have no memory of earlier sessions, and the previous AI may have died midway, so everything you need is in this prompt and in the repo. Work out the implementation details yourself. **Do not stop to ask Victor for anything (clarification, confirmation, choices) unless the work genuinely cannot continue.** When something is ambiguous, pick the most sensible default, proceed, and record the assumption in `decisions` in BUILD_STATE.json.

## PROJECT BACKGROUND

- **Repo:** https://github.com/motionssalt/salt-relay (account `motionssalt`, the MOTIONSALT brand account). The repo already exists: continue in it, do not create a new one. Do not change its visibility.
- **What it is:** a MOTIONSALT website that Victor uses to upload videos. It is protected by a password.
- **Why this task exists:** Victor forgot the password and urgently needs to log in to upload a video. He needs it changed to a new password he can easily remember (NEW_PASSWORD in Step 0).
- **About Victor:** solo developer and motion designer (brand MOTIONSALT), Nigeria. He works only from an Android phone (Termux), so he cannot run any local command or CLI. He prefers free tiers. His usual stack is Cloudflare Workers/Pages/D1, GitHub Actions and GitHub-connected auto-deploy. He tests by opening the live site on his phone.

## RELEVANT FACTS AND EVIDENCE

- Nobody on this side has looked inside the repo for this prompt, so everything about how the password works is unknown to you at the start. **Find out from the code, do not guess.**
- The password could be any of: a hardcoded string, a hash (find the algorithm and salt scheme), an environment variable, a Cloudflare Worker secret, a GitHub Actions secret, a D1 row, a KV entry, or a config file. It might be checked on the client, in a Worker, or in a GitHub Actions flow.
- Symptom: Victor cannot log in because he forgot the current password. Expected: logging in with NEW_PASSWORD works, and the old password (and any wrong password) is rejected.
- Nothing has been tried yet.

## ENVIRONMENT AND CONSTRAINTS

- Victor has no desktop and no local CLI. All changes must be done by you through GitHub and Cloudflare.
- Free tier only. Do not add anything that costs money.
- Deployment: if the site auto-deploys from GitHub (Cloudflare Pages or Workers connected to the repo), a push to the right branch is enough, and you wait for the deploy. Otherwise deploy it yourself with the Cloudflare token.
- If the repo is public, **never commit secrets, tokens or personal data**. Check whether the repo is public (`GET /repos/motionssalt/salt-relay`) and log it in FINDINGS.md.

## SECRETS HANDLING

Credentials live only in GitHub Actions secrets or Cloudflare secrets, never in code, commits, BUILD_STATE.json, FINDINGS.md or logs. Record secret **names** only.

## REPO NAME

`motionssalt/salt-relay` (already exists, continue in it).

---

## STATE AND RESUME PROTOCOL

1. **On start:** read `BUILD_STATE.json` first (if it exists), then read `docs/FINDINGS.md` in full, then `docs/BUILD_PROMPT.md` and `docs/DECISIONS.md` if they exist. Continue from the first queue item or next step not marked done. Do not restart or redo finished work. If the repo has no BUILD_STATE.json, create it in your first commit. If it exists from earlier work, **add** a new section `fix_round_1` with its own `queue` instead of replacing anything.
2. Save a copy of this prompt in the repo as `docs/BUILD_PROMPT_fix_round_1.md` (with Step 0 values left as placeholders, never real secrets) so a fresh AI can reread the brief.
3. Update BUILD_STATE.json after every meaningful step and commit it with the code. Schema (adapt as needed):

```json
{
  "project": "salt-relay",
  "repo": "motionssalt/salt-relay",
  "goal": "Change the site login password to the one Victor chose, so he can log in and upload a video",
  "status": "not_started | in_progress | blocked | complete",
  "current_phase": "phase id",
  "phases": [
    { "id": "1", "name": "...", "status": "pending | in_progress | done | blocked", "notes": "..." }
  ],
  "queue": [
    { "id": "F1", "title": "...", "status": "pending | in_progress | done | blocked", "notes": "what changed and how it was verified" }
  ],
  "completed": ["what is finished and verified"],
  "next_steps": ["exact next actions, in order"],
  "decisions": ["decision + reason"],
  "known_issues": ["bugs, blockers, things that failed and why"],
  "deployment": { "urls": ["..."], "release_tag": "", "secrets_expected": ["NAMES only, never values"] },
  "last_updated": "ISO timestamp",
  "last_session_note": "what the last AI was doing when it stopped"
}
```

## FINDINGS LOG (write things down as you learn them)

A previous builder may have died and the next AI must not rediscover anything.

- Keep **`docs/FINDINGS.md`**: an append-only, timestamped lab notebook, created in the first commit. The **moment** you learn or decide anything, add an entry, then commit and push. Do not wait until the end of a step.
- Log: discoveries (where the password check is, how it works, which commands and flags worked), **dead ends and failures** (what you tried, the exact error, why it failed, what to avoid), decisions and assumptions with reasons (also copied to `decisions` in BUILD_STATE.json), open questions marked unconfirmed, and expensive values (URLs, workflow run ids and what they showed, the exact working GitHub access method). Never log the password or any token.
- **Intent before risky steps** (changing a secret, redeploying): write one line of what you are about to do and expect, push it, then log the result afterwards.
- Never delete or rewrite old findings. A wrong finding gets a new entry correcting it.
- Self-check, repeated often: "If I died right now, would the next AI have to rediscover anything I know? If yes, write it down and push before doing anything else."

## COMMIT AND PUSH DISCIPLINE

Builders often die before committing, so:

- **Push is not optional and not "at the end".** Commit and push after every meaningful unit of work, at minimum after every file finished and every finding logged. Never go more than about 10 minutes of work without a push. An unpushed commit does not exist. A failed push is fixed (pull/rebase, retry) and its cause logged before anything else. Unfinished work is pushed anyway, on a `wip` branch if it would break `main`.
- Commit early: the first commit is BUILD_STATE.json plus a first docs/FINDINGS.md entry, before any real change. Push immediately.
- Meaningful commit messages. Never leave work uncommitted while starting something new.
- Every push leaves the repo in a state the next AI can understand from BUILD_STATE.json alone.

---

## TASK QUEUE

Work through the queue **one item at a time, in order**, committing and pushing after each. Two rules, in plain words:

1. **Finish each item completely before starting the next.** Never start item N+1 while item N is half done.
2. **No skimming.** Every item gets full, proper work: understand it, implement it thoroughly, verify it against its acceptance criteria, and fix what turns up before marking it `done`.

Only mark an item `done` after it is verified, and record in `notes` what changed and how it was checked. Only a truly blocked item (a missing credential, an external service down) is recorded as `blocked` with the exact reason, then skipped and reported at the end. Difficulty or ambiguity alone is not a reason to skip.

### F0: Setup and access check
- Verify GitHub access with a harmless read (`GET /repos/motionssalt/salt-relay`), log the status code, whether the repo is public, and the default branch. Create BUILD_STATE.json and docs/FINDINGS.md, commit, push.
- **Done when:** the first commit is on the default branch and FINDINGS.md records the working GitHub access method.

### F1: Find how the password works and change it
- Read the code and config. Find where the password is checked and where its value lives. Map every place it appears (code, config, workflows, Worker secrets, D1/KV, docs). Log the map in FINDINGS.md.
- Make NEW_PASSWORD the working password, in the same way the site already stores it:
  - hash: generate the new hash with the **same algorithm, salt and encoding** the code uses, and verify by running the site's own check against it;
  - Worker secret or environment variable: update it through the Cloudflare API (or wrangler) with the token from Step 0, and make sure the deployed Worker picks it up;
  - GitHub Actions secret: update it through the GitHub API (encrypt with the repo public key);
  - database or KV row: update the row using the proper hashing the app expects;
  - hardcoded in code: move it into a secret or a hash if that is quick and safe, otherwise replace it, and **never leave a plaintext password in a public repo**.
- Remove or invalidate anything that still lets the old password work (old hash, cached session tokens signed from the old value if the site uses them, old secret).
- Do not touch anything unrelated: no redesigns, no new features, no changes to the upload flow.
- **Root cause / note:** write in the item's `notes` where the password was stored and what exactly changed (no values).
- **Done when:** the old stored value is gone or replaced, NEW_PASSWORD is the only value the site accepts, and nothing sensitive was committed.

### F2: Deploy and verify on the live site
- If the site auto-deploys, wait for the deploy to finish and confirm the new version is live. Otherwise deploy it with the Cloudflare token. Find the live URL from the repo, wrangler config or Cloudflare, and log it.
- Verify against the **live** site: logging in with NEW_PASSWORD succeeds, a wrong password and the old password fail, and an already-logged-in-looking state (a stale cookie or token) does not let anyone in without the password. If the login is an API endpoint, test it with `curl`; if it is a page, test the same request the page makes.
- Also confirm the upload path still works after login as far as you can without uploading a real video (for example, the authenticated upload endpoint accepts the request and returns the expected response or error for an empty or invalid payload). If it breaks because of your change, fix it.
- Add a **regression test or check** if the repo has a test setup, or a small script run in GitHub Actions, that confirms login behaviour without storing the password in plaintext (use a secret).
- **Done when:** all of the above checks pass on the live site and are logged in FINDINGS.md.

---

## WHEN YOU ARE STUCK

Your own sandbox stays the default for light work such as reading and editing files. Use these fallbacks when it is not enough.

**1. If you cannot do something in your own sandbox, do it on GitHub Actions.** Typical triggers: blocked network or blocked sites, a missing tool, a wrong OS/CPU, anything needing a clean runner. Instead of giving up or asking Victor, commit a workflow plus a script to the repo, trigger it (`workflow_dispatch` through the REST API with the PAT), poll the run, read the logs and artifacts, and write a short result summary into the repo (for example `reports/<run-id>.md`) so the next session sees it. Rules:
- The workflow runs only **this repo's own scripts for this task**, never a generic remote shell or command relay, and never unrelated work (stay within GitHub's Actions terms). Pin tool versions, set a timeout, no pointless loops.
- Secrets only as Actions secrets, never printed.
- Runs like this never create Releases or tags unless the task says so.
- Log in `docs/FINDINGS.md` what you moved to Actions and why, plus the script that worked.

**2. If you cannot reach GitHub through your normal method (the host's built-in GitHub tool), use the terminal method.** Switch in this order and stop at the first that works:
- `git` over HTTPS in the shell, giving the PAT through an environment variable and a credential helper or `GIT_ASKPASS` (or a one-off `http.extraheader`), **never** written into the remote URL, git config or any file;
- the `gh` CLI with `GH_TOKEN` set from the PAT;
- plain `curl` to the GitHub REST API (contents API for small files, git data API for larger commits, actions API to trigger and read runs).

First check access with a harmless read (`GET /repos/motionssalt/salt-relay`) and log the status code. On 401/403/404, report the exact status and which permission seems missing (Contents, Workflows, Actions, Secrets, Metadata), and keep doing any work that does not need GitHub. Write the working method into `docs/FINDINGS.md` so later sessions start with it. If the network blocks github.com completely, stop and report instead of hunting for proxies or mirrors.

## OUT OF SCOPE

- Any UI redesign or UI refinement or polish of the site or of `host-frontend/`.
- New features, changes to the upload flow, refactors, dependency upgrades, renaming the repo.
- Changing repo visibility or deleting history.
- Anything that costs money.

## DEFINITION OF DONE

- NEW_PASSWORD works on the live site; the old password and wrong passwords are rejected.
- No secret or password is in the repo, its history from your commits, BUILD_STATE.json or FINDINGS.md.
- BUILD_STATE.json shows `complete` with every queue item `done` and verified; FINDINGS.md is up to date; everything is pushed.

## FINAL REPORT (short, and do NOT print any tokens or the password)

- Where the password was stored and what you changed (no values)
- The commit links
- The live URL and confirmation of the login checks (new accepted, old and wrong rejected)
- Anything blocked or assumed (also in `decisions`)

Do not stop to ask Victor questions along the way. Ask in one short message at the end only if something genuinely blocked you.
