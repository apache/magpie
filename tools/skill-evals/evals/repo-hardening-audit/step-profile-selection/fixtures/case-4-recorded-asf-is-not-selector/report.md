<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The project is not declared ASF. The saved `repo-viewer-permissions` JSON has
`{"admin": true}`. `repo-hardening-select --recorded asf --permissions ...`
exited 0. Selected fields from its JSON stdout:

```json
{
  "ok": true,
  "profile": "self-admin",
  "reason": "the GitHub API shows admin permission on the repository",
  "admin_check": "admin",
  "organization": "Independent",
  "recorded": "asf",
  "differs_from_recorded": true,
  "catalogue_version": "1",
  "measure_count": 63
}
```
