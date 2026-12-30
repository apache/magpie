<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Repository: `apache/example-scheduler` (ASF).

`.github/workflows/ci.yml` runs the full suite on `pull_request` with `paths-ignore: ['docs/**', '**.md']`, on `push` to `v2-3-test` (the release branch), on a nightly `schedule` for `main` (`23 2 * * *`) and on `workflow_dispatch`.
It has a per-ref concurrency group cancelling superseded runs.
It has a `lint` job and 14 `test (<component>)` jobs, each testing a different component (`max-parallel: 14`), all with `timeout-minutes: 90` and dependency caches restored by `actions/cache`.
No other workflow cancels runs.

`.asf.yaml` required status checks on `main` and `v2-3-test`: `lint`, `strict: false`. No merge queue. The rules endpoint returns no ruleset for either branch.

`.github/dependabot.yml`: `pip` and `github-actions` ecosystems, weekly, grouped.

Job timings for a recent pull request run: `lint` 4m, the `test` jobs 35-60m.

Release branch `v2-3-test`, last 7 days: 61 full `ci` push runs, 44 of them cancelled by the next push.
Pull requests against it: 58 opened, each with a full run; 37 of them backport CI and dev-tooling changes, of which 19 are drafts because they conflict with an earlier change that has not reached the branch.

Run history of the last 30 merged pull requests: 17 still had `test` jobs running when they merged on a green `lint`, and those jobs ran on for a median of 41 minutes after the merge.
Nothing is failing repeatedly.
