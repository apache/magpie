<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-01 · Require fresh approval on the default branch

A change needs a PR and at least one approval that still covers the latest push.

## Why it matters

**What it is.** A rule on the default branch that accepts a change only through a pull request whose approval still covers its latest commit.
Approvals are dismissed when new commits arrive, and the last push needs approval from someone other than the person who made it.

**What it protects.** The code that goes into your next release.

**If you skip it.** Whoever holds one maintainer's token, taken from a laptop or a leaked log, can push a commit straight to the default branch and the next release ships it.
In 2021 two unreviewed commits reached the PHP source tree under two core developers' names, through a compromise of the project's own git server
([announcement](https://news-web.php.net/php.internals/113838)); a review rule enforced on a forge the attacker could not reach would have kept them out of a release.
Without dismissal of stale approvals, an author can also get a harmless change approved and push something else before merging.

**Before you turn it on.** Every change, a maintainer's one-line fix included, now needs a pull request and a second person's approval.
Bots and scripts that push directly to the default branch stop working until they open pull requests or get a narrow exception, kept in a separate ruleset.
A project with a single active maintainer cannot meet the approval rule alone, and the rule is set by a repository admin.
<!-- asf-only -->
A commit-then-review project is not pressed to require approved pull requests: the guide asks how the project reviews changes and moves this measure accordingly.
<!-- /asf-only -->

## How it is checked

- **GitHub API** Combine active rulesets from `ruleset-list` and `ruleset-get` with `branch-protection-get` for the default branch.
  Check the approval count, dismissal of stale reviews, approval by someone other than the last pusher and any bypass of the push or review rules.

**Pitfall** A PR-only bypass can still skip the approvals in that ruleset.
Keep any CI exception in a separate ruleset.

## Change routes

- `self-admin` Propose the pull request rule in an active default-branch ruleset through the API.
- `delegated` Draft a request listing the review options and the bypass actors for the repository admins.
- `asf` Propose a raw `.asf.yaml` review ruleset with no bypass, keeping any Write role exception confined to CI.
