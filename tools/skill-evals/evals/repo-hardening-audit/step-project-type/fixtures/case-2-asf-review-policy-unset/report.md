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
  "project_type": "active",
  "target_level": null,
  "review_policy": null
}
```

`repo-hardening-project-type` exited 0. Its JSON:

```json
{
  "ok": true,
  "project_type": "active",
  "means": "regular commits or releases, or several people committing",
  "target_level": "standard",
  "signals": {
    "cloud": [],
    "publishing": []
  },
  "activity": {
    "known": true,
    "commits": 60,
    "authors": 5,
    "tags": 2
  },
  "notes": [],
  "recorded": "active",
  "differs_from_recorded": false,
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
