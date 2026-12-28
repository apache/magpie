<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-09 · Restrict updates that trigger publication

Only the publish job should be able to update a branch that publishes on push.

## Why it matters

**What it is.** A ruleset on a branch that publishes whenever it is pushed, such as a website branch, so that only the publish job can update it.

**What it protects.** Whatever that branch publishes: a website, its download page, documentation.

**If you skip it.** Anyone with write access, or their stolen token, can push to that branch and publish at once, with no pull request and no review of what goes out.
On a website branch that can mean a download page pointing at a tampered file.

**Before you turn it on.** People and bots that pushed to that branch by hand can no longer do so; changes go through the source branch and the publish job.
The identity the publish job pushes with must be one no other workflow shares, or those workflows can still push.
A repository admin sets the ruleset.
<!-- asf-only -->
Under the ASF profile the exemption is a deploy key held in an environment only the main branch can use, which INFRA provides on request.
<!-- /asf-only -->

## How it is checked

- **GitHub API** Inspect the matching ruleset's `update` restriction, bypass actors and modes.
  Ask who else can use the exempt identity if the ruleset cannot establish exclusive access.

**Pitfall** A shared app identity can represent several workflows.
Keep job exclusivity UNKNOWN until its use is confirmed.

## Change routes

- `self-admin` Propose an API ruleset with only the GitHub Actions app exempt and restrict its write access to the publish job.
- `delegated` Draft an admin request for an Actions app as the sole bypass and confirmation of the job's exclusive access.
- `asf` Propose a `DeployKey` bypass in `.asf.yaml` and draft an INFRA request for a key held only in a main-only environment (H-SC-06).
