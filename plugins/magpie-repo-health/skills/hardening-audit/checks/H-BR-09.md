<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-09 · Restrict updates that trigger publication

Only the publish job should be able to update a branch that publishes on push.

- **GitHub API** Inspect the matching ruleset's `update` restriction, bypass actors and modes.
  Ask who else can use the exempt identity if the ruleset cannot establish exclusive access.

**Pitfall** A shared app identity can represent several workflows.
Keep job exclusivity UNKNOWN until its use is confirmed.

## Change routes

- `self-admin` Propose an API ruleset with only the GitHub Actions app exempt and restrict its write access to the publish job.
- `delegated` Draft an admin request for an Actions app as the sole bypass and confirmation of the job's exclusive access.
- `asf` Propose a `DeployKey` bypass in `.asf.yaml` and draft an INFRA request for a key held only in a main-only environment (H-SC-06).
