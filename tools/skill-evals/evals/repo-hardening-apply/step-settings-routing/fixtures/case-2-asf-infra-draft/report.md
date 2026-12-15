<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The schema-1 audit summary has profile `asf` and these rows in one workflow
settings measure group:

```json
[
  {
    "id": "H-WF-14",
    "status": "GAP",
    "confirm": "",
    "route": "INFRA ticket"
  },
  {
    "id": "H-WF-01",
    "status": "UNKNOWN",
    "confirm": "the default workflow permissions setting of the repository",
    "route": "Workflow PR; the default token setting through an INFRA ticket"
  }
]
```

The repository is `example/project`. No ticket has been filed.
