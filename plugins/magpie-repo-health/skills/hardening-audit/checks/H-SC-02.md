<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-02 · Protect environments that hold secrets

Only reviewed branches should reach secrets, and publishing needs a required reviewer.

## Why it matters

**What it is.** Each environment that holds secrets accepts jobs only from reviewed branches, and the environment that publishes releases also has a required reviewer.

**What it protects.** The secrets in those environments, and the release step they unlock.

**If you skip it.** An environment open to every branch gives its secrets to any branch someone can push, so moving secrets into environments gains nothing.
Without a reviewer, a stolen token is enough to run the publish job, and nobody else sees the release before it goes out.

**Before you turn it on.** Every release waits for a reviewer's approval click, so make sure more than one person can give it.
Jobs from branches outside the allowed list stop at the environment.
A repository admin sets the branch policies and reviewers.

## How it is checked

- **GitHub API** For each environment with secret names, check the branch policies, required reviewers, zero wait timer and explicit self-review policy.
- **Files** Trace workflow environment names back to publishing jobs and their possible refs, then compare with H-BR-02.

**Pitfall** A generic protected-branches policy can include branches with weaker review rules than the default branch.

## Change routes

- `self-admin` Have the repository admin set explicit branch policies and review rules through the environments API.
- `delegated` Draft an admin request naming each environment, allowed branch pattern and reviewer.
- `asf` Propose `.asf.yaml` environments with `User` reviewers and explicit `wait_timer: 0` and `prevent_self_review` settings.
