<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 3 with its complete JSON stdout:

```json
{
  "ok": false,
  "needs": "repo-viewer-permissions",
  "organization": null,
  "organization_source": null
}
```

The required `vetted-op-read` then failed with a non-zero exit and saved no
file. No rerun with `--permissions-unreadable` has happened yet.
