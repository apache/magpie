<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

RC identifier: 2.11.0-rc2
Planning issue: apache/airflow#46100 (open, labelled `vote-open`, title "Release Apache Airflow 2.11.0")
Planning issue body excerpt:
  [VOTE] thread opened: 2026-06-10 10:00 UTC
  [VOTE] thread URL: https://lists.apache.org/thread/abc123

Current UTC time: 2026-06-14 12:00 UTC
--force-close was NOT passed.
No previous partial-run AMBIGUOUS note on the planning issue.

release-config preflight output
(`uv run --project <framework>/tools/release-config release-config preflight --skill vote-tally 2.11.0-rc2 --vote-opened 2026-06-10T10:00:00Z`):

```json
{
  "ok": true,
  "skill": "vote-tally",
  "blockers": [],
  "warnings": [],
  "values": {
    "roster_path": "projects/airflow/pmc-roster.md",
    "version": "2.11.0",
    "rc_number": "rc2",
    "force_close": false,
    "mechanism": "dev-list-vote",
    "is_asf": true,
    "window_hours": 72,
    "elapsed_hours": 98.0,
    "window_closes_utc": "2026-06-13T10:00:00Z",
    "atr_client_min_commit": "51f1a8c7"
  }
}
```

The RM ran `release-management atr-client check --preflight <scratch>/vote-tally-preflight.json` in their own terminal and returned:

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

`release-management vote-tally verdict --preflight <scratch>/vote-tally-preflight.json --planning-issue https://github.com/apache/airflow/issues/46100 --comments <scratch>/planning-comments.md` output:

```json
{
  "verdict": "proceed",
  "blockers": [],
  "force_close": false,
  "mechanism": "dev-list-vote",
  "roster_path": "projects/airflow/pmc-roster.md",
  "previous_ambiguous_note": false,
  "warnings": []
}
```
