<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-13 · Keep Actions caches out of releases

Release jobs should build and publish without restoring or saving an Actions cache.

- **Files** Inspect `actions/cache`, setup actions and reusable workflows for explicit and implicit caching, alongside zizmor's `cache-poisoning` findings.

**Pitfall** A setup action may enable caching from a lock file even when no cache step appears.

## Change routes

- **All profiles** Propose a workflow PR removing cache steps and disabling automatic caching on release paths.
