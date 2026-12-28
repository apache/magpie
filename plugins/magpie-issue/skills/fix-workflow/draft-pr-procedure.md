<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Draft PR procedure

Companion to [`SKILL.md`](SKILL.md). The three actions Step 9 performs once `--draft-pr` is passed and the user explicitly confirms after the hand-back artefact, following the adversarial review in [pre-pr-adversarial-review.md](pre-pr-adversarial-review.md).

The skill:

1. Shows the user the proposed PR title, body, and diff (one
   final review surface).
2. On explicit confirmation, pushes the branch to the user's fork
   with `git-push-branch <worktree> <branch> fork <branch> new`
   (`--caller issue-fix-workflow`, per
   [vetted-git-publish.md](vetted-git-publish.md), after the pre-push
   checks pass in the sandbox), then opens a **draft** PR from the
   fork against `<upstream>:<default-branch>` with
   `gh pr create --web --draft` (`git-pr-create` opens no drafts), pre-filling the body with `--body-file`
   (a file written with the Write tool, including the generative-AI disclosure block)
   and `--title` with a title in your own words, single-quoted and made only of letters, digits, spaces and `. , : ( ) / _ -`,
   so the human
   reviews the title, body, and disclosure in the browser before
   submitting — per
   [`AGENTS.md` → *"Always open PRs with `gh pr create --web`"*](../../../../AGENTS.md#commit-and-pr-conventions).
   Never non-draft; never on autopilot; never submitted without the
   browser step.
3. Does NOT post to `<issue-tracker>`, does NOT self-assign, does
   NOT transition workflow state. Those remain the maintainer's
   actions.

Without `--draft-pr`, this step is skipped entirely. The
hand-back artefact is the terminal output.
