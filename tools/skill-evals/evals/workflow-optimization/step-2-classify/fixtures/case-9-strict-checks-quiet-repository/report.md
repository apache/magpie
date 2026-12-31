<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Repository: `apache/example-parser` (ASF).

`.github/workflows/ci.yml` has one job, `verify`, which builds and tests with Maven.
It runs on `pull_request` with `paths-ignore: ['docs/**', '**.md']`, on a weekly `schedule` (`37 4 * * 2`) and on `workflow_dispatch`, with a per-ref concurrency group cancelling superseded runs, `timeout-minutes: 15`, Maven dependencies cached by `actions/setup-java`, and the Maven Build Cache Extension enabled, so only changed modules are tested.

`.asf.yaml`:

```yaml
github:
  protected_branches:
    main:
      required_status_checks:
        strict: true
        contexts: [verify]
```

No merge queue. The rules endpoint returns no ruleset for `main`.

`.github/dependabot.yml`: `maven` and `github-actions` ecosystems, weekly, grouped.

Run summary (7 days): `3 ci [pull_request]`, `1 ci [schedule]`, nothing failing repeatedly.
Job timings for a recent pull request run: `verify` 6.2m.

Pull requests: 1 merged into `main` in the last 7 days, 2 open, none waiting to merge.
None of the last 30 merged pull requests has a merge commit from `main`.
