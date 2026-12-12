<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-MN-05 · Schedule repository health checks

A recurring OpenSSF Scorecard or equivalent run makes changes in repository practices visible.

- **Files** Locate the schedule in the workflow and check that its event reaches the analysis and reporting steps.

**Pitfall** A job guarded by a push-only condition can skip every scheduled run.

## Change routes

- **All profiles** Propose a workflow PR adding the schedule and making its results available to maintainers.
