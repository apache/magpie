<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Release-branch pull requests

Companion to [`SKILL.md`](SKILL.md), Steps 2 to 5.
Each live release branch the maintainer confirmed in the audit (the summary's `release_branches`) gets its own pinning pull request, based on that branch.
Only H-WF-02 applies there; the update-bot change for those branches lives in the default branch's `dependabot.yml`, so it goes into the default-branch pull request.
The design: [Pin actions on every live release branch](../../../../docs/designs/2026-12-30-pin-release-branches.md).

Below, `<B>` is the release branch and `<dir>` its name with `/` as `__`.

## Plan

Nothing is written yet: the plan runs on the audit's copy of the branch's workflow files.

```bash
uv run --project <framework>/tools/repo-hardening repo-hardening-apply-files \
  --summary <scratch>/hardening-summary.json --repo <workspace>/branches/<dir> --repository <upstream> \
  --branch <B> --default-branch <default_branch> [--allowlist <workspace>/saved/allowlist.yml] \
  [--image-digest <IMAGE>=sha256:<digest>]... --refs-dir <scratch>/hardening-refs \
  --diff <scratch>/hardening-apply-<dir>.diff --drafts-dir <workspace>/hardening-apply-<dir>
```

`--allowlist` only under `asf`.
Exits 3 and 1 are handled as in Step 2.
An empty diff means the branch is already pinned: say so; it gets no pull request.
Under `asf`, the notes name the pins to commits the allowlist does not list yet; the pull request body lists them under "For Infra to list".

## Show and ask

A pin stays safe only while an update bot proposes its updates, so first settle whether one covers `<B>`.
It does when the audit's H-DP-01 row already covers `<B>`, or when the default-branch change the maintainer accepted in this run adds its block (an H-DP-01 note `github-actions updates added for <B>`).
It does not when that change was declined or not offered, or when an H-DP-01 `manual` item says Renovate does not update `<B>` or is to be checked by hand.
For a branch it does not cover, before its diff, say plainly that its pins will not be kept current and will go stale on that branch, and ask whether to go on with it anyway; on anything but a yes, drop that branch.

Show each branch's diff in full, with its `notes` and `manual` items, and ask: apply these edits on `<B>` as one local commit?
One branch at a time; a no for one branch drops only that branch.

## Branch and commit

On a yes for that branch, as in Step 4 and [vetted-git-publish.md](vetted-git-publish.md), with these differences:

1. Refresh the branch, not the policy's `pr_base`: `git-fetch <checkout> <B>`, then `git rev-parse <upstream_remote>/<B>` in the sandbox for its full SHA.
2. `git-worktree-add <checkout> <path> hardening-pin-<dir>-<date> <that SHA>`.
   It refuses a release branch whose harness paths changed since its fork point, unless the branch matches `[git] fast_forward_bases`: that refusal stops this branch only.
   Show it and go on with the next; widening the policy is the maintainer's change, never this skill's.
3. Run the plan command again with `--repo <worktree>` in place of the saved copy, and `--write`.
   If its diff differs from the one approved (the branch moved), show it and ask again.
4. Check, stage and commit with the files of `<workspace>/hardening-apply-<dir>/`: `paths.txt` and `commit-message.txt`, the harness attribution paragraph added as in Step 4.

## Open the pull request

After the default-branch pull request, for each committed branch on its own:

1. Show `pr_title` (it ends with ` on <B>`) and `<workspace>/hardening-apply-<dir>/pr-body.md` as they will be sent, and ask: open this pull request as-is, or edit it?
2. Once they are final, run the adversarial review in [pre-pr-adversarial-review.md](pre-pr-adversarial-review.md) over this branch's change.
3. Only on a yes to this pull request:
   1. `prek run --hook-stage pre-push --from-ref <upstream_remote>/<B> --to-ref hardening-pin-<dir>-<date>` in the sandbox.
   2. `git-push-branch <worktree> hardening-pin-<dir>-<date> fork hardening-pin-<dir>-<date> new`.
   3. `git-pr-create` opens only against `pr_base`, so open this one in the browser, as its own bare command line, with the fork owner from `vetted-op-git policy`:

      ```bash
      gh pr create --web --repo <upstream> --base <B> --head <fork-owner>:hardening-pin-<dir>-<date> --title "<pr_title>" --body-file <workspace>/hardening-apply-<dir>/pr-body.md
      ```

      The user checks the form and submits it there.

A yes to one pull request never covers another, and a declined or refused one does not stop the next.
When the vetted git steps are unavailable for a branch (no `[git]` values, no grant), stop that branch at what was done, and name what the policy or `operator-git.toml` lacks, as [vetted-git-publish.md](vetted-git-publish.md) does; never draft a raw `git push` for the user.
