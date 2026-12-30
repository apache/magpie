<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- asf-only -->
# ASF repositories

ASF projects do not administer their GitHub repositories directly.
Most settings are declared in `.asf.yaml` and applied by the ASF's configuration service, and the rest are changed by INFRA on request.
Releases follow the ASF release policy rather than a registry's defaults.
These measures cover what that setup adds.

## The failures

- **A setting that never applied.** The configuration service cannot read GitHub teams, so a team named in `.asf.yaml` can prevent later rulesets from being applied, while the file still looks right.
  The error goes to the commits@ list, not to the person who merged the change.
- **A required check that never reports.** A check name in `.asf.yaml` that no workflow job produces leaves every pull request waiting.
- **A release users cannot verify.** A signature made with a key missing from the project's `KEYS` file, or an artefact without a checksum on dist.apache.org, cannot be checked by users.

## The measures

- No teams in `.asf.yaml`, and the live settings checked after each change:
  [H-ASF-01](../../../hardening-audit/checks/H-ASF-01.md), [H-ASF-03](../../../hardening-audit/checks/H-ASF-03.md).
- Required checks that match real job names:
  [H-ASF-05](../../../hardening-audit/checks/H-ASF-05.md).
- No action that relies on a `*` entry in the ASF actions allowlist, on any live branch:
  [H-ASF-06](../../../hardening-audit/checks/H-ASF-06.md).
- Releases that follow the ASF release policy, with ATR registration where trusted publishing is used:
  [H-ASF-04](../../../hardening-audit/checks/H-ASF-04.md).

## Before you start

`.asf.yaml` changes are ordinary pull requests, but their effect is only visible after merge: watch commits@ for errors, and let the guide's next audit read the settings back.
Changes `.asf.yaml` cannot express go to INFRA as a ticket, which the guide drafts and you file.
<!-- /asf-only -->
