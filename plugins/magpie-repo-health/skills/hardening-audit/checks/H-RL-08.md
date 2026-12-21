<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-08 · Upload only from protected release tags

A registry upload should run only from a release tag that only release managers can create and that no one can move or delete.

- **GitHub API** Check that the upload job's environment allows only tag deployments,
  that an active tag ruleset with no bypass blocks updating and deleting those tags,
  and that an active tag ruleset blocks creating them for everyone but a release-managers team.
- **Files** Find the jobs that upload to a package registry and check that each has an environment and that no branch push, pull request, schedule or workflow run triggers its workflow.

**Pitfall** Rulesets cannot name single people as bypass actors, so restricting creation needs a team of release managers.

## Change routes

- `self-admin` Propose the workflow PR, create the tag-update ruleset through the API, and create the environment, the release-managers team and the tag-creation ruleset by hand.
- `delegated` Pair the workflow PR with a draft request to the repository admins for the tag rulesets and the environment.
- `asf` Propose the workflow PR with the environment and the tag-update ruleset in `.asf.yaml`, and draft an INFRA ticket for a release-managers team and the tag-creation ruleset, which names a team `.asf.yaml` must not carry (H-ASF-01).
