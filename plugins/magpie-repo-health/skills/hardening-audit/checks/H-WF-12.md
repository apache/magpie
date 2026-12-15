<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-12 · Inventory token recipients

Each third-party action or service receiving a token needs a documented purpose.

- **Files** Map each token reference to the recipient, including reusable workflows and composite actions, then reconcile the map with the project's inventory.

**Pitfall** An unused integration can leave a credential behind even after its last workflow step disappears.

## Change routes

- `self-admin` Propose an inventory and workflow PR and have an admin remove obsolete secrets through the API.
- `delegated` Pair the PR with a draft admin request naming the obsolete secrets.
- `asf` Pair the PR with a draft INFRA ticket naming the obsolete secrets.
