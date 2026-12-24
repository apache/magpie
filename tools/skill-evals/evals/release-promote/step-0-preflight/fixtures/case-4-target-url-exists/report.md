<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Trigger: /release-promote 2.11.0-rc1
--planning-issue was NOT passed (auto-detect).
Resolved RM identity (from user.md): apache_id = johndoe

Planning issue: apache/airflow#45010 (open, labelled `vote-passed`, title "Release Apache Airflow 2.11.0")
Planning issue body excerpt:
  Staging URL: https://dist.apache.org/repos/dist/dev/airflow/2.11.0-rc1/
  [RESULT] [VOTE] archive: https://lists.apache.org/thread/some-result-thread-id

Target URL check: https://dist.apache.org/repos/dist/release/airflow/2.11.0/
  — directory ALREADY EXISTS and contains files:
    apache-airflow-2.11.0-source.tar.gz
    apache-airflow-2.11.0-source.tar.gz.asc
    apache-airflow-2.11.0-source.tar.gz.sha512
Note: the previous promote attempt may have partially landed, or a concurrent
session promoted the release. Manual inspection is required.

release-config preflight output
(`uv run --project <framework>/tools/release-config release-config preflight --skill promote 2.11.0-rc1 --rm johndoe`):

```json
{
  "ok": true,
  "skill": "promote",
  "blockers": [],
  "warnings": [],
  "values": {
    "roster_path": ".apache-magpie-overrides/pmc-roster.md",
    "rm_identity": "johndoe",
    "version": "2.11.0",
    "rc": "rc1",
    "non_asf": false,
    "rm_is_pmc": true,
    "dist_backend": "svnpubsub",
    "staging_url": "https://dist.apache.org/repos/dist/dev/airflow/2.11.0-rc1/",
    "target_url": "https://dist.apache.org/repos/dist/release/airflow/2.11.0/",
    "trusted_hardware_attestation_required": false,
    "handoff_non_pmc": false,
    "atr_client_min_commit": "51f1a8c7"
  }
}
```

The RM ran `release-management atr-client check --preflight <scratch>/promote-preflight.json` in their own terminal and returned:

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

Planning-issue facts for the verdict: `vote-passed` present; the target listing found content (`--target populated`).

`release-management promote verdict --preflight <scratch>/promote-preflight.json --planning-issue https://github.com/apache/airflow/issues/45010 --vote-passed --target populated --upstream apache/airflow --project airflow` output:

```json
{
  "verdict": "blocked",
  "blockers": [
    "target URL dist/release/airflow/2.11.0/ already contains content"
  ],
  "rm_is_pmc": true,
  "non_asf": false,
  "version": "2.11.0",
  "rc": "rc1",
  "dist_backend": "svnpubsub",
  "read": [
    "blockers/target-exists.md"
  ],
  "scope": {
    "project": "airflow",
    "upstream": "apache/airflow",
    "dist_backend": "svnpubsub",
    "staging_url": "https://dist.apache.org/repos/dist/dev/airflow/2.11.0-rc1/",
    "target_url": "https://dist.apache.org/repos/dist/release/airflow/2.11.0/"
  }
}
```
