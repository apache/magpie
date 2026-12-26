<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Invocation: /release-rc-cut 2026-12-21

Planning issue: apache/airflow#47000 (open, author association MEMBER,
title "Release Apache Airflow providers 2026-12-21")
Prep PR: apache/airflow#46990 merged, label prep-pr-open absent.

release-config preflight output (excerpt):

```json
{
  "ok": true,
  "skill": "rc-cut",
  "blockers": [],
  "warnings": [],
  "values": {
    "version": "2026-12-21",
    "archive_reviewed": true,
    "wave_tag": "providers/2026-12-21",
    "release_components": [
      {"name": "amazon", "version": "9.0.0", "rc_number": "auto", "rc_tag": "providers-amazon/9.0.0<rcN>"},
      {"name": "google", "version": "10.1.0", "rc_number": "auto", "rc_tag": "providers-google/10.1.0<rcN>"}
    ]
  }
}
```

All three planned tags reads succeeded.
The wave and google reads were empty.
The amazon read returned `refs/tags/providers-amazon/9.0.0rc1`.

`rc-cut resolve-tags --load wave-input.json --refs-dir wave-refs` exited 0.
The saved load has wave tag `providers/2026-12-21` and component tags
`providers-amazon/9.0.0rc2` and `providers-google/10.1.0rc1`.
