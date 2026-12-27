<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Repository: `apache/example-codec` (ASF).

`.github/workflows/ci.yml` has jobs `test`, `fuzz-lexer`, `fuzz-parser` and `fuzz-writer`, each compiling the crate with its own checkout and toolchain setup, all with `timeout-minutes: 45`, and `Swatinem/rust-cache` in every job.
The three fuzz jobs have `if: contains(github.event.pull_request.labels.*.name, 'fuzz')`; few pull requests carry that label.
It runs on `pull_request` with `paths-ignore: ['docs/**', '**.md']` and on `push` to `main` (no merge queue), with a concurrency group cancelling pull request runs.

`.asf.yaml` lists no required status checks.

`.github/dependabot.yml`: `cargo` and `github-actions` ecosystems, weekly, grouped.

Run summary: `40 ci [pull_request]`, `15 ci [push]`, nothing failing repeatedly.
Job timings for a recent pull request run:

```
job  run-time  queue-time
  test  6.5m  1.0m
  fuzz-lexer: skipped
  fuzz-parser: skipped
  fuzz-writer: skipped

jobs: 1, median run 6.5m, short (<2m): 0
```
