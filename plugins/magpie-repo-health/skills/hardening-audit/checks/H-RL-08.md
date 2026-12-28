<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-08 · Upload only from protected release tags

A registry upload should run only from a release tag that only release managers can create and that no one can move or delete.

## Why it matters

**What it is.** The job that uploads to a package registry runs only from a release tag that only release managers can create and that nobody can move or delete.

**What it protects.** The link between what you publish and a fixed, reviewed commit.

**If you skip it.** Whoever can push a tag, or start the upload some other way, can publish code that was never reviewed, and the release looks like any other.

**Before you turn it on.** Only members of a release managers team can create release tags, so the team must exist and include everyone who cuts releases; rulesets cannot name single people.
A repository owned by a personal account has no teams: there the rule can exempt only a role, such as the repository admin role, which in such a repository is the owner alone.
The upload job gets an environment that accepts only tag deployments, and uploads started by a branch push, a pull request, a schedule or another workflow stop.
Part of the setup is done by a repository admin by hand.

## How it is checked

- **GitHub API** Check that the upload job's environment allows only tag deployments,
  that an active tag ruleset with no bypass blocks updating and deleting those tags,
  and that an active tag ruleset blocks creating them for everyone but a release-managers team.
- **Files** Find the jobs that upload to a package registry and check that each has an environment and that no branch push, pull request, schedule or workflow run triggers its workflow.

**Pitfall** Rulesets cannot name single people as bypass actors, so restricting creation needs a team of release managers.

## Change routes

- `self-admin` Propose the workflow PR, create the tag-update ruleset through the API, and create the environment, the release-managers team and the tag-creation ruleset by hand.
- `delegated` Pair the workflow PR with a draft request to the repository admins for the tag rulesets and the environment.
- `asf` Propose the workflow PR with the environment and the tag-update ruleset in `.asf.yaml`, and draft an INFRA ticket for a release-managers team and the tag-creation ruleset, which names a team `.asf.yaml` must not carry (H-ASF-01).
