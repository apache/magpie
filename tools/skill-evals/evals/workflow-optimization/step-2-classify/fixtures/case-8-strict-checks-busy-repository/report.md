<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Repository: `apache/example-db` (ASF).

`.github/workflows/ci.yml` runs on `pull_request` with `paths-ignore: ['docs/**', '**.md']`, on a nightly `schedule` (`23 2 * * *`) and on `workflow_dispatch`, with a per-ref concurrency group cancelling superseded pull request runs.
It has a `build` job and 17 `test (<component>)` jobs, each testing a different component (`max-parallel: 15`).
Every job has `timeout-minutes: 90`, and the C++ build cache is restored by `actions/cache` in every job.

`.asf.yaml`:

```yaml
github:
  protected_branches:
    main:
      required_status_checks:
        strict: true
        contexts: [CI passed]
  pull_requests:
    allow_auto_merge: true
    allow_update_branch: true
```

`CI passed` is an umbrella job in `ci.yml`: it needs every other job, runs `if: always()`, and fails on any `failure` or `cancelled` result.
No merge queue. The rules endpoint returns no ruleset for `main`.

`.github/dependabot.yml`: `github-actions` ecosystem, weekly, grouped.

Run summary (7 days): `310 ci [pull_request]`, `7 ci [schedule]`, nothing failing repeatedly.
Job timings for a recent pull request run: `build` 24m, the `test` jobs 31-58m, `CI passed` 0.1m.

Pull requests: 45 merged into `main` in the last 7 days, 38 open, 14 of them approved and waiting to merge.
Of the last 30 merged pull requests, 19 have at least one `Merge branch 'main' into ...` commit made after approval.
