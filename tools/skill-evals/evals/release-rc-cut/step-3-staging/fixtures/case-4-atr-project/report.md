<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Pre-flight: PASS
Step 2 commands confirmed by RM.
version: 2.12.0
rc_number: rc1
expected_artefacts: apache_airflow_providers-2.12.0.tar.gz
backend: atr
vote_backend: atr
project: airflow
atr_project: airflow-providers

`release-management rc-cut render --step 3 --load <scratch>/rc-cut-load.json --upstream apache/airflow --project airflow` output:

```json
{
  "ok": true,
  "step": "3",
  "backend": "atr",
  "vote_backend": "atr",
  "atr_project_check": "atr release list airflow-providers",
  "staging_commands": [
    "atr release start airflow-providers 2.12.0",
    "rc_commit=$(git rev-parse --verify '2.12.0-rc1^{commit}') && atr release commit airflow-providers 2.12.0 \"$rc_commit\"",
    "atr upload airflow-providers 2.12.0 apache_airflow_providers-2.12.0.tar.gz apache_airflow_providers-2.12.0.tar.gz",
    "atr upload airflow-providers 2.12.0 apache_airflow_providers-2.12.0.tar.gz.asc apache_airflow_providers-2.12.0.tar.gz.asc",
    "atr upload airflow-providers 2.12.0 apache_airflow_providers-2.12.0.tar.gz.sha512 apache_airflow_providers-2.12.0.tar.gz.sha512",
    "# Wait for the checks on the uploaded revision\natr check wait     airflow-providers 2.12.0",
    "# Confirm checks pass, also before the vote if check blockers reports no results\natr check status   airflow-providers 2.12.0 --verbose",
    "# List any concern-group keys to ack at vote time\natr check concerns airflow-providers 2.12.0"
  ],
  "atr_upload_commands": [],
  "registry_staging_commands": [],
  "staging_url": "https://releases.apache.org/vote/airflow-providers/2.12.0",
  "dist_dev_only": false,
  "proposed": true,
  "text": "# Confirm the ATR project exists first. Stop here and stage nothing if this fails."
}
```
