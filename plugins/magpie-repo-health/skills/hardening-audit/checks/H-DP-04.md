<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-DP-04 · Enable Dependabot alerts

Maintainers need alerts for affected dependencies already in the repository.

- **GitHub API** Check `dependabot-alerts-status` for exit 0.
  A 404 means alerts are off only if the viewer is a confirmed admin.
  Otherwise keep the result UNKNOWN and ask an admin to check.

**Pitfall** A working version-update schedule does not establish whether alerts are enabled.

## Change routes

- `self-admin` Propose enabling alerts through the repository API.
- `delegated` Draft an admin request to confirm and, if necessary, enable alerts.
- `asf` Propose `github.dependabot_alerts` in an `.asf.yaml` PR and check the live setting after merge.
