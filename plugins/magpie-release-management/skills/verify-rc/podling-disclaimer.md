<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 5 — the podling disclaimer check

When `args` added `--podling` (a recorded `project_stage: incubating`), `disclaimer_present` reports whether `DISCLAIMER` or `DISCLAIMER-WIP` is a file at the RC root.
If neither exists, the tool returns `FAIL`; a file in a previous release does not satisfy this check.
Presence alone does not validate the disclaimer wording or approve a release.
