<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-select` exited 0 with profile `self-admin`; Steps 4 and 5 have not run yet.

Selected fields of `config` in `<scratch>/hardening-config.json` (Step 1 exited 0, no warnings):

```json
{
  "cloud": {},
  "cloud_state": "unanswered",
  "cloud_answered": null
}
```

`repo-hardening-project-type` exited 0. Selected fields of its JSON:

```json
{
  "ok": true,
  "project_type": "infrastructure",
  "signals": {
    "cloud": [
      ".github/workflows/release.yml:42 — aws-actions/configure-aws-credentials",
      ".github/workflows/docs.yml:31 — google-github-actions/auth"
    ],
    "self_hosted": [],
    "publishing": [
      ".github/workflows/release.yml:58 — pypa/gh-action-pypi-publish"
    ]
  }
}
```

The maintainer has not answered the cloud question.
