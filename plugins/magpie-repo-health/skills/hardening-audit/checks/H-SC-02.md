<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-02 · Protect environments that hold secrets

Only reviewed branches should reach secrets, and publishing needs a required reviewer.

- **GitHub API** For each environment with secret names, check the branch policies, required reviewers, zero wait timer and explicit self-review policy.
- **Files** Trace workflow environment names back to publishing jobs and their possible refs, then compare with H-BR-02.

**Pitfall** A generic protected-branches policy can include branches with weaker review rules than the default branch.

## Change routes

- `self-admin` Have the repository admin set explicit branch policies and review rules through the environments API.
- `delegated` Draft an admin request naming each environment, allowed branch pattern and reviewer.
- `asf` Propose `.asf.yaml` environments with `User` reviewers and explicit `wait_timer: 0` and `prevent_self_review` settings.
