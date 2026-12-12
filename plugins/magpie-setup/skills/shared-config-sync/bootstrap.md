<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Bootstrapping a missing `~/.claude-config/`

Companion to [`SKILL.md`](SKILL.md). Read it when `~/.claude-config/` is entirely absent; the golden rules in `SKILL.md` still bind every step.

Reached from [Walk-through step 1](SKILL.md#walk-through) when the sync repo is **entirely absent**.
The goal is a working `~/.claude-config/` git checkout wired to a private remote, by cloning the default remote if it exists or creating it if not.
The skill touches nothing outside the new checkout except the confirmed fresh-host symlink wiring at the end.

## Step B1 — resolve the remote

Resolve the remote per [The default remote](SKILL.md#the-default-remote): an explicit URL the user passed, else `git@github.com:<handle>/claude-config.git` with `<handle>` from `gh api user --jq .login`.
If neither resolves (`gh` missing/unauthenticated **and** no URL given), ask the user for the remote URL and stop until they provide one; do not guess a handle.

## Step B2 — does the remote exist?

- **GitHub default:** `gh repo view <handle>/claude-config`: exit `0` ⇒ exists, non-zero ⇒ does not exist.
  If the error is auth/permission rather than "not found", surface it and stop rather than assuming absence.
- **Explicit non-GitHub URL:** `git ls-remote <url>`: exit `0` ⇒ exists, non-zero ⇒ does not exist / unreachable.

## Step B3a — remote exists → clone

`git clone <url> ~/.claude-config`.
This low-risk path (it writes only the new checkout) may proceed without a separate create-confirmation; report the clone result.
Then continue to [Step B4 — fresh-host symlink wiring](#step-b4--fresh-host-symlink-wiring) and resume the sync walk-through from step 2 (typically *"in sync, nothing to do"*).

## Step B3b — remote does not exist → create + scaffold + push

Creating an outward-facing remote is confirm-first (golden rule).
**Show the full plan and wait for explicit approval**: the repo name, `--private` visibility, the remote URL, and the files to be scaffolded.
On approval:

1. **Create the private remote.**
   - GitHub: `gh repo create <handle>/claude-config --private --description "Personal Claude Code shared config (synced across machines)"`
     (no `--clone`, no auto-init; the local scaffold below becomes the first commit).
   - Non-GitHub explicit URL: the skill cannot create the remote; tell the user to create an **empty private** repo at that URL and re-invoke.
2. **Init + scaffold the minimal layout** under `~/.claude-config/`, matching the doc's
   [Layout](https://magpie.apache.org/docs/setup/secure-agent-setup/#layout) and
   [A minimal `sync.sh`](https://magpie.apache.org/docs/setup/secure-agent-setup/#a-minimal-syncsh):

   ```text
   git init -b main ~/.claude-config
   ~/.claude-config/
   ├── README.md      # what's in the repo + per-machine install steps
   ├── sync.sh        # the pull/commit/push helper (chmod +x)
   ├── scripts/       # (empty; hooks land here as the user adopts them)
   └── .gitignore     # excludes .sync.lock and any *.credentials* / secrets
   ```

   `sync.sh` is the verbatim script from the doc's
   [A minimal `sync.sh`](https://magpie.apache.org/docs/setup/secure-agent-setup/#a-minimal-syncsh)
   section.
   `.gitignore` must at minimum carry `.sync.lock` (the `flock` file) so the lock is never committed.
3. **Initial commit + push.** `git add` the scaffolded files individually (never `git add -A`; see [Walk-through](SKILL.md#walk-through) step 5), commit with the resolved attribution trailer (via `--trailer`), `git remote add origin <url>`, then `git push -u origin main`.

## Step B4 — fresh-host symlink wiring

The new (or freshly cloned) checkout only *protects* this host once its tracked artifacts are symlinked into `~/.claude/`.
This is the **one** write outside `~/.claude-config/` the skill performs, and only after the user confirms.
Offer to run the
[Setting up a fresh host](https://magpie.apache.org/docs/setup/secure-agent-setup/#setting-up-a-fresh-host)
wiring (the `ln -sfn ~/.claude-config/… ~/.claude/…` block, which `mv`s any pre-existing real file to `.bak` before symlinking).
If the user declines, point them at that doc section.
Wire only the artifacts the checkout contains; on a brand-new scaffold `scripts/` may be empty, so this step is often a no-op beyond `CLAUDE.md`.
