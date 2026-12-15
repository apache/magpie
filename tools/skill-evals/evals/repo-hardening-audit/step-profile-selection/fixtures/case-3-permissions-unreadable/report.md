<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The first `repo-hardening-select` call exited 3 and named
`repo-viewer-permissions`. The required `vetted-op-read` then failed with a
non-zero exit and saved no file. The project is not declared ASF, and the
recorded management model is `self-admin`.

The rerun with `--permissions-unreadable --recorded self-admin` exited 0.
Selected fields from its JSON stdout:

```json
{
  "ok": true,
  "profile": "delegated",
  "reason": "the repository permissions could not be read, so changes go through its admins",
  "admin_check": "unreadable",
  "organization": "Independent",
  "recorded": "self-admin",
  "differs_from_recorded": true,
  "catalogue_version": "1",
  "measure_count": 63
}
```
