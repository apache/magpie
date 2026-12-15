<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-DP-03 · Review dependency changes before merge

Contributors should see the dependency changes introduced by their PR.

- **Files** Find the job invoking `actions/dependency-review-action` and follow its trigger, filters and conditions for a PR changing a manifest or lock file.

**Pitfall** A job triggered only on pushes to the default branch reports too late for review.

## Change routes

- **All profiles** Propose a PR wiring the action into the pull request workflow and covering all dependency paths.
