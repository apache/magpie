<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-08 · Require signed commits

The default branch accepts only commits whose signatures GitHub verifies.

- **GitHub API** Check for an enforced `required_signatures` rule matching the default ref, including inherited rules and any bypasses.

**Pitfall** A history full of verified badges says nothing about whether the next unsigned commit would be accepted.

## Change routes

- `self-admin` Propose a default-branch ruleset with required signatures through the API.
- `delegated` Draft an admin request to require signatures on the default branch.
- `asf` Add the signature requirement to the default-branch ruleset in an `.asf.yaml` PR.
