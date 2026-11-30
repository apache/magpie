<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-fix — opening the PR outside `git-pr-create`, and the backport label

Companion to Step 9 (*Open the PR on the public `<upstream>` repo*) of [`SKILL.md`](SKILL.md).

`git-pr-create` targets the policy's `pr_base`; a PR against another base branch (a backport branch from 5a), or a project with no `[git]` values configured, opens with `gh pr create --web` instead, which the user submits from the browser:

```bash
gh pr create --web --repo <upstream> --base <base-branch> \
  --title "<neutral title>" \
  --body-file <scratch>/pr-body-<issue>.md
```

`<scratch>` is the session scratch directory as an absolute path (fall back to `$TMPDIR`); `gh` may run outside the sandbox, where `$TMPDIR` differs, so pass it absolute paths.

If a backport label is needed, apply the one chosen in 5e (vocabulary in [`<project-config>/fix-workflow.md`](../../../../<project-config>/fix-workflow.md#backport-labels)) after the PR is created:

```bash
gh pr edit <PR-NUMBER> --repo <upstream> --add-label "<backport-label>"
```

The backport bot fires only on merge, so applying the label right away is safe and keeps it from being forgotten.
