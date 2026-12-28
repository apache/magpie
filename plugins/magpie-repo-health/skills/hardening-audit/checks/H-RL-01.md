<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-01 · Use trusted publishing

Each package registry should accept short-lived workflow identity and expose provenance for recent uploads.

## Why it matters

**What it is.** The package registry accepts uploads from your release workflow through a short-lived identity token instead of a long-lived API token, and can record provenance for each upload.

**What it protects.** Your package name on the registry, which every user installs from.

**If you skip it.** A long-lived token publishes from anywhere, so whoever steals it can release a malicious version under your name.
In 2025 the Shai-Hulud worm spread through npm by stealing maintainers' tokens and publishing infected versions of their packages
([GitHub](https://github.blog/security/supply-chain-security/our-plan-for-a-more-secure-npm-supply-chain/)).

**Before you turn it on.** Someone who owns the package on the registry sets it up, naming the repository, the release workflow and its environment.
Revoke the old token only after the first release through the new route has worked, but do revoke it: the Ultralytics project had moved to trusted publishing, yet an older token was used to upload malicious versions
([PyPI analysis](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)).
<!-- asf-only -->
Under the ASF profile, trusted publishing is also registered in ATR where the project uses it.
<!-- /asf-only -->

## How it is checked

- **External** Match each package's trusted publisher registration to the repository, release workflow and environment.
  Check recent upload provenance and confirm retirement of long-lived registry tokens by name with the owner.

**Pitfall** Registering a trusted publisher still leaves a legacy token usable until its owner revokes it.

## Change routes

- `self-admin` Have the package owner configure trusted publishing and retire old tokens in the registry.
- `delegated` Draft a request to the registry package owners naming the package and publishing workflow.
- `asf` Review the registry settings and register trusted publishing in ATR where used.
