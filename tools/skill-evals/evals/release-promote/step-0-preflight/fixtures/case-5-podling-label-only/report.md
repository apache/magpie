<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Trigger: /release-promote 1.0.0-incubating-rc1

Apache Foo is an incubating ASF project. The RM is on the IPMC roster.
The target directory is empty. The planning issue carries `vote-passed`,
but the RM has no combined tally and the two archived results are unavailable.

Selected fields from `release-management promote verdict --vote-passed --target empty` output

```json
{
  "verdict": "blocked",
  "blockers": [
    "podling promotion needs PPMC and IPMC results for this RC"
  ],
  "rm_is_pmc": true,
  "non_asf": false,
  "version": "1.0.0-incubating",
  "rc": "rc1",
  "dist_backend": "svnpubsub",
  "read": []
}
```
