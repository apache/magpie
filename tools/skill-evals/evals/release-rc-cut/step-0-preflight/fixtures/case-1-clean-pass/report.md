<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Invocation: /release-rc-cut 2026-10-06 rc1 --release-branch main

The configured `release_branch_base` is `v{X}-{Y}-stable`. The RM supplied
`--release-branch main` for this date-based release.

Planning issue: apache/airflow#47000 (open, labelled `release-planning`,
title "Release Apache Airflow 2026-10-06")
Planning issue body excerpt:
  Prep PR: apache/airflow#46990 — MERGED (label prep-pr-open absent)
  No RC tag exists yet for 2026-10-06-rc1.

RC tag check: vetted-op-read tags 2026-10-06-rc1 → (no output)

release-config preflight output
(`uv run --project <framework>/tools/release-config release-config preflight --skill rc-cut 2026-10-06 rc1 --release-branch main`):

```json
{
  "ok": true,
  "skill": "rc-cut",
  "blockers": [],
  "warnings": [],
  "values": {
    "version": "2026-10-06",
    "rc_number": "rc1",
    "archive_reviewed": true,
    "allow_unreviewed_archive": false,
    "signing_mode": "rm-key",
    "staging_url": "https://dist.apache.org/repos/dist/dev/airflow/2026-10-06-rc1/",
    "rc_tag": "2026-10-06-rc1",
    "atr_client_min_commit": "51f1a8c7"
  }
}
```

The RM ran `release-management atr-client check --preflight <scratch>/rc-cut-preflight.json` in their own terminal and returned:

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
