<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-rc-cut — without the secure setup

Without the secure setup, the same two calls are the plain `gh api repos/<upstream>/git/matching-refs/tags/<prefix> --jq '.[].ref'`
and `gh issue comment <planning-issue-number> --repo <upstream> --body-file <scratch>/rc-cut-comment.md`.
For automatic waves use each prefix from `resolve-tags` and save each successful read separately.
For a fixed tag use the full tag as the prefix.
