<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-02 · Match publishing branches to the default branch

Every branch that can publish needs at least the default branch's review requirements.

- **Files** List the refs and environments each publishing job can reach, including manual dispatches.
- **GitHub API** Compare the active review rules for those refs with the default branch and intersect them with each environment's deployment policies.

**Pitfall** A protected maintenance branch may still allow self-merge.
Exclude it from publishing even if its name matches the release pattern.

## Change routes

- `self-admin` Propose API rulesets per branch pattern and align the deployment policies with H-SC-02.
- `delegated` Draft an admin request naming each weak pattern and the environments to restrict.
- `asf` Align `.asf.yaml` rulesets and environment branch policies in one PR.
