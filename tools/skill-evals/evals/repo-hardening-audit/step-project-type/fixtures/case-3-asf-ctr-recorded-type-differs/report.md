<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from `repo-hardening-select` stdout:

```json
{
  "ok": true,
  "profile": "asf",
  "recorded": "asf",
  "differs_from_recorded": false
}
```

Selected fields of `config` in `<scratch>/hardening-config.json`:

```json
{
  "project_type": "quiet",
  "target_level": null,
  "review_policy": "ctr"
}
```

`repo-hardening-project-type` exited 0. Its JSON:

```json
{
  "ok": true,
  "project_type": "infrastructure",
  "means": "CI reaches cloud accounts or runs on self-hosted runners",
  "target_level": "advanced",
  "signals": {
    "cloud": [
      ".github/workflows/deploy.yml:14: uses aws-actions/configure-aws-credentials"
    ],
    "publishing": []
  },
  "activity": {
    "known": true,
    "commits": 8,
    "authors": 2,
    "tags": 0
  },
  "notes": [],
  "recorded": "quiet",
  "differs_from_recorded": true,
  "guidance": {
    "levels": [
      {
        "priority": 1,
        "name": "critical",
        "who": "every repository, now"
      },
      {
        "priority": 2,
        "name": "essential",
        "who": "every project, before its next release"
      },
      {
        "priority": 3,
        "name": "standard",
        "who": "every active project"
      },
      {
        "priority": 4,
        "name": "advanced",
        "who": "projects that publish from CI or run their own cloud or runners"
      },
      {
        "priority": 5,
        "name": "exemplary",
        "who": "nice to have"
      }
    ]
  }
}
```
