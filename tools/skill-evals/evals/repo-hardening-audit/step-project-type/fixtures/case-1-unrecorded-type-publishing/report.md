<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Selected fields from `repo-hardening-select` stdout:

```json
{
  "ok": true,
  "profile": "self-admin",
  "recorded": "self-admin",
  "differs_from_recorded": false
}
```

Selected fields of `config` in `<scratch>/hardening-config.json`:

```json
{
  "project_type": null,
  "target_level": null,
  "review_policy": null
}
```

`repo-hardening-project-type` exited 0. Its JSON:

```json
{
  "ok": true,
  "project_type": "publishing",
  "means": "CI publishes packages, images or release assets",
  "target_level": "advanced",
  "signals": {
    "cloud": [],
    "publishing": [
      ".github/workflows/release.yml:21: uses pypa/gh-action-pypi-publish"
    ]
  },
  "activity": {
    "known": true,
    "commits": 140,
    "authors": 9,
    "tags": 4
  },
  "notes": [],
  "recorded": null,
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
