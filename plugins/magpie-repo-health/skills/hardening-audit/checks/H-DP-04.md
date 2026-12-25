<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-DP-04 · Enable Dependabot alerts

Maintainers need alerts for affected dependencies already in the repository.

## Why it matters

**What it is.** GitHub alerts the maintainers when a dependency the repository uses has a published vulnerability.

**What it protects.** Your users, from known vulnerabilities shipped in your releases.

**If you skip it.** A dependency with a public advisory and an available fix stays in your releases until someone happens to notice, while attackers read the same advisory.

**Before you turn it on.** Turning alerts on can surface a backlog for older dependencies that someone has to triage.
Alerts are separate from version updates, so a working update schedule does not mean alerts are on.
A repository admin enables them.

## How it is checked

- **GitHub API** Check `dependabot-alerts-status` for exit 0.
  A 404 means alerts are off only if the viewer is a confirmed admin.
  Otherwise keep the result UNKNOWN and ask an admin to check.

**Pitfall** A working version-update schedule does not establish whether alerts are enabled.

## Change routes

- `self-admin` Propose enabling alerts through the repository API.
- `delegated` Draft an admin request to confirm and, if necessary, enable alerts.
- `asf` Propose `github.dependabot_alerts` in an `.asf.yaml` PR and check the live setting after merge.
