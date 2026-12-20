<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-audit-report — failure modes

## Failure modes

| Symptom | Likely cause | Remediation |
|---|---|---|
| Pre-flight blocked — no planning issue | Issue title does not match version | Supply `--planning-issue <url>` explicitly |
| Pre-flight blocked — `audit_log_path` missing | Key not set in `release-management-config.md` | Add `audit_log_path` to the config |
| Many `MISSING` fields | Planning issue did not record lifecycle URLs | RM updates the planning issue with the missing URLs, then reruns |
| `REDACTED` field | Field source is non-public | Review the privacy boundary; if the field should be public, add it to the planning issue from a public source |
