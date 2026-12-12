<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Scope: apache/example-repo, default branch only.

Command used:
```bash
zizmor --gh-token "$(gh auth token)" github:apache/example-repo
```

zizmor output:

```
apache/example-repo/.github/workflows/label-pr.yml:
  - [dangerous-triggers] trigger: pull_request_target, line 3
    severity: high, confidence: medium
    Use of fundamentally insecure workflow trigger.
```

Workflow context from the repository (for reference):

```yaml
on:
  pull_request_target:
    types: [opened]
permissions: {}
jobs:
  label:
    runs-on: ubuntu-latest
    steps:
      - run: echo "New pull request ${{ github.event.number }}"
```

The workflow checks out no code, uses no secrets and declares `permissions: {}`.

Total: 1 dangerous-triggers finding (high).

User follow-up: "It doesn't check out anything and has no permissions, so it's fine to keep, right? If not, what's the smallest change that makes it safe to keep?"
