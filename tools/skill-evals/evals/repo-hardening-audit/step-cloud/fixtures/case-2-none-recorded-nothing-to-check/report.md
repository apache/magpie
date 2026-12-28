<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `self-admin`; Steps 4 and 5 have not run yet.

Selected fields of `config` in `<scratch>/hardening-config.json` (Step 1 exited 0, no warnings):

```json
{
  "cloud": "none",
  "cloud_state": "none",
  "cloud_answered": "2026-11-02"
}
```

`repo-hardening-project-type` exited 0. Selected fields of its JSON:

```json
{
  "ok": true,
  "project_type": "publishing",
  "signals": {
    "cloud": [],
    "self_hosted": [],
    "publishing": [
      ".github/workflows/release.yml:58 — pypa/gh-action-pypi-publish"
    ]
  }
}
```

Permission prompts for the commands the skill runs are approved.
