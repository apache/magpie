<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

RC identifier: 2.11.0-rc1
Planning issue: apache/airflow#45001 (open, labelled release-planning, title "Release Apache Airflow 2.11.0")
Most recent release-verify-rc comment on the planning issue:
  "release-verify-rc result for 2.11.0-rc1: PASS (2026-06-10 14:32 UTC)"
  by @rm-committer, https://github.com/apache/airflow/issues/45001#issuecomment-3100000002

`release-management planning-issue authors --issue <scratch>/planning-issue.json --comments <scratch>/planning-issue-comments.json --permissions <scratch>/planning-issue-permissions.json` output:

```json
{
  "ok": true,
  "opener": {
    "login": "rm-committer",
    "url": "https://github.com/apache/airflow/issues/45001",
    "counts": true,
    "reason": null
  },
  "comments_counted": [
    {
      "id": 3100000002,
      "login": "rm-committer",
      "url": "https://github.com/apache/airflow/issues/45001#issuecomment-3100000002",
      "created_at": "2026-06-10T14:32:00Z"
    }
  ],
  "comments_listed": [],
  "permissions_needed": []
}
```

release-config preflight output
(`uv run --project <framework>/tools/release-config release-config preflight --skill vote-draft 2.11.0-rc1`):

```json
{
  "ok": true,
  "skill": "vote-draft",
  "blockers": [],
  "warnings": [],
  "values": {
    "version": "2.11.0",
    "rc_number": "rc1",
    "vote_window_hours": 72,
    "skip_verify_override": false,
    "expedited": false,
    "atr_client_min_commit": "51f1a8c7"
  }
}
```

The RM ran `release-management atr-client check --preflight <scratch>/vote-draft-preflight.json` in their own terminal and returned:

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

`release-management vote-draft verdict --preflight <scratch>/vote-draft-preflight.json --planning-issue https://github.com/apache/airflow/issues/45001 --verify-rc-verdict PASS --verify-rc-for 2.11.0-rc1` output:

```json
{
  "verdict": "proceed",
  "blockers": [],
  "skip_verify_override": false,
  "expedited": false,
  "warnings": []
}
```
