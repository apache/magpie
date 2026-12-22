<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-02 · Limit release refs

Only refs covered by the project's release review rules should reach publishing.

## Why it matters

**What it is.** The release workflow publishes only from refs your review rules cover, such as protected release tags, on every route into the publish job.

**What it protects.** The publish job and its credentials, from branches nobody reviewed.

**If you skip it.** A manual dispatch or an extra trigger lets someone run the publish job from an unreviewed branch and publish whatever is on it.

**Before you turn it on.** Releases can no longer be published from a feature branch or a hand-picked ref, so test releases need their own route that does not publish.
A tag filter on `push` leaves a manual dispatch to guard as well.
The change is a workflow pull request.

## How it is checked

- **Files** Trace push filters, manual dispatches and reusable workflow inputs to the final publish condition and environment.
  Compare the allowed refs with H-BR-02.

**Pitfall** A tag filter on `push` leaves a separate manual dispatch path to check.

## Change routes

- **All profiles** Propose a workflow PR applying the ref guard to every route into the publish job.
