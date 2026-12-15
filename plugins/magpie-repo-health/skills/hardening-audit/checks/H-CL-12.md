<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-12 · Detect drift on a schedule

A recurring read-only plan should surface changes made outside infrastructure code.

- **Files** Check the schedule, target directories, plan identity, read-only options and reporting of a non-empty diff.
  Verify the scheduled path cannot reach an apply step.

**Pitfall** A workflow that reports only command failures can hide a successful plan with changes.

## Change routes

- **All profiles** Propose a workflow PR that reports drift separately from plan errors and leaves remediation to review.
