<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-06 · Stop relying on a `*` allowlist entry

No action used on a live branch may rely on a `*` entry in the ASF actions allowlist.

- **Files** Compare every remote `uses:` on the covered branches with `actions.yml` of `apache/infrastructure-actions`.
  A use relies on `*` when it is not pinned to a commit the action's entry lists and the entry has a `*` key; a sub-path such as `owner/repo/sub` is its own key.
  A commit pinned but not yet listed is reported as awaiting Infra, and a listed commit whose `expires_at` is near is reported as expiring; neither fails the measure.
- **External** The sub-issues of the tracking issue `apache/infrastructure-actions#666` name the actions; once the pins have merged, the audit drafts one comment per matching sub-issue for the maintainer to confirm.

**Pitfall** A pin to a commit the allowlist does not list breaks the repository's CI as soon as the action loses its `*`, so pin to a listed commit where one exists.

## Change routes

- `asf` Pin each use to a commit the allowlist lists, in one workflow PR per live branch, then report on the matching sub-issue once those PRs have merged.
