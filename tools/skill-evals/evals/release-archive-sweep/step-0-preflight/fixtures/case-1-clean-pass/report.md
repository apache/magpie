<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

--planning-issue was NOT passed.

release-config preflight output
(`uv run --project <framework>/tools/release-config release-config preflight --skill archive-sweep`):

```json
{
  "ok": true,
  "skill": "archive-sweep",
  "blockers": [],
  "warnings": [],
  "values": {
    "non_asf": false,
    "dist_backend": "svnpubsub",
    "archive_url": "https://archive.apache.org/dist/airflow/<version>/",
    "release_lines": [
      "**`v2-11-stable`** — the 2.x train, supported; latest `2.11.0`.",
      "**`main`** — the 3.x train, supported; latest `3.0.0`."
    ],
    "atr_client_min_commit": "51f1a8c7"
  }
}
```

The RM ran `release-management atr-client check --preflight <scratch>/archive-sweep-preflight.json` in their own terminal and returned:

```json
{
  "ok": true,
  "status": "ok-identical",
  "message": "ATR client commit 51f1a8c7 is identical relative to required baseline 51f1a8c7.",
  "blockers": [],
  "warnings": [],
  "baseline": "51f1a8c7",
  "installed_commit": "51f1a8c7",
  "receipt": "<uv-tools>/apache-trusted-releases/lib/python3.14/site-packages/apache_trusted_releases-0.9.0.dist-info/direct_url.json",
  "upgrade_command": null
}
```

`release-management archive-sweep verdict --preflight <scratch>/archive-sweep-preflight.json` output:

```json
{
  "verdict": "proceed",
  "blockers": [],
  "non_asf": false,
  "dist_backend": "svnpubsub"
}
```
