<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Apache Magpie — release-announce-draft overrides](#apache-magpie--release-announce-draft-overrides)
  - [Override 1 — Move the release line to its next version](#override-1--move-the-release-line-to-its-next-version)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Magpie — release-announce-draft overrides

Agent-readable overrides `release-announce-draft` applies when the Apache Magpie release manager announces a Magpie release.
Contract: [`docs/setup/agentic-overrides.md`](../docs/setup/agentic-overrides.md).

## Override 1 — Move the release line to its next version

The version on a `vX-Y-test` branch is the version that line releases next,
and [`backport-commit.yml`](../.github/workflows/backport-commit.yml) puts every backport pull request in the milestone of that version
(`project.version` in `pyproject.toml` without its `.dev` suffix).
So once a release of a line is announced, that line has to move on, or later backports land in the milestone of a version that is already out.

After Step 3, for a release `X.Y.Z` tagged from `vX-Y-stable`, propose to the release manager, each as its own confirmed action:

1. **A pull request against `vX-Y-test`** that sets `project.version` in `pyproject.toml` to `X.Y.(Z+1).dev<YYYYMMDDHHMM>` (the UTC time now),
   then runs the rest of the dev-version bump's steps:
   `check-family-plugins.py --fix`, `uv lock` and `refresh-reconciled-stamp.py`
   ([`CONTRIBUTING.md` → Bumping the dev version](../CONTRIBUTING.md#bumping-the-dev-version)).
   `bump-dev-version.py` only moves an existing stamp, so the new base version is set by hand.
2. **The milestone `X.Y.(Z+1)`** on `apache/magpie`, when it does not exist yet; without it the backport workflow opens backport pull requests with no milestone and says so in its run.
3. **A pull request against `main`** that updates the line's entry in [`release-trains.md`](release-trains.md#release-branches-currently-in-flight) to "Next release is `X.Y.(Z+1)`".

Until the first of these merges, a backport to `vX-Y-test` still gets the milestone `X.Y.Z`: move it by hand.
List all three, with their state, under *Next steps* in the Step 4 hand-back.
