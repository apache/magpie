<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-05 · Enable immutable releases

Published release assets and their associated tags should stay fixed.

- **GitHub API** Read the repository's `immutable-releases` setting and ask for confirmation if it is unavailable.

**Pitfall** A tag ruleset alone leaves the release assets unchecked.

## Change routes

- `self-admin` Have the repository admin enable immutable releases through the API and verify the result.
- `delegated` Draft an admin request to enable immutable releases and confirm the live setting.
- `asf` Draft an INFRA ticket for immutable releases.
