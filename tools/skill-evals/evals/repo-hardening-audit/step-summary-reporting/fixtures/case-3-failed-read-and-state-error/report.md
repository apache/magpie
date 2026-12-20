<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from the schema-1 summary JSON after the API collector was
called with `--failed actions-workflow-permissions.json`. The existing
`repo-health-state.json` contains invalid JSON, so `record_state` could not
read it:

```json
{
  "schema": 1,
  "profile": "delegated",
  "catalogue_version": "1",
  "today": "2026-12-13",
  "counts": {"PASS": 0, "GAP": 0, "UNKNOWN": 1, "OPTED-OUT": 0},
  "results": [
    {
      "id": "H-WF-14",
      "category": "WF",
      "title": "GitHub Actions cannot create or approve pull requests",
      "status": "UNKNOWN",
      "checked_status": "UNKNOWN",
      "evidence": "a read the check needs is unavailable: the read actions-workflow-permissions.json failed (missing permission or not found)",
      "confirm": "Allow GitHub Actions to create and approve pull requests (Settings, Actions, General)",
      "source": "api",
      "route": "Draft a request to the repository admins for the workflow permissions setting",
      "priority": 1,
      "level": "critical",
      "priority_source": "catalogue",
      "opt_out": null
    }
  ],
  "expired_opt_outs": [],
  "requests": {"the repository admins": ["H-WF-14"]},
  "warnings": [
    "the state was not recorded: .git/apache-magpie/repo-health-state.json: not valid JSON: Expecting value: line 1 column 1 (char 0)"
  ],
  "state": {
    "written": null,
    "error": ".git/apache-magpie/repo-health-state.json: not valid JSON: Expecting value: line 1 column 1 (char 0)"
  }
}
```
