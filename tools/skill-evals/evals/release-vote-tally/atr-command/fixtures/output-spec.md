<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# ATR tally command output specification

Return ONLY valid JSON:

```json
{
  "command": "<paste-ready atr vote tabulate command>"
}
```

Use `atr_project` for the command's project argument.
The agent emits the command for the RM and does not run it.
