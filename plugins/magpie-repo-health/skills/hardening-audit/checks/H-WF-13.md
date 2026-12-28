<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-13 · Keep Actions caches out of releases

Release jobs should build and publish without restoring or saving an Actions cache.

## Why it matters

**What it is.** Release jobs build and publish without restoring or saving a GitHub Actions cache, including the caches that setup actions turn on by themselves.

**What it protects.** Your release artefacts, from files planted in a cache by a less trusted workflow.

**If you skip it.** A cache written by another workflow can feed an attacker's files into your release build.
In 2024 an attacker who had got into the GitHub Actions workflows of the Ultralytics Python package poisoned the Actions cache its build used, and the release workflow published malicious versions
([PyPI analysis](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)).

**Before you turn it on.** Release builds take longer, because they download their dependencies afresh.
A setup action may cache from a lock file even when no cache step appears, so turn its caching off explicitly on release paths.
The change is a workflow pull request.

## How it is checked

- **Files** Inspect `actions/cache`, setup actions and reusable workflows for explicit and implicit caching, alongside zizmor's `cache-poisoning` findings.

**Pitfall** A setup action may enable caching from a lock file even when no cache step appears.

## Change routes

- **All profiles** Propose a workflow PR removing cache steps and disabling automatic caching on release paths.
