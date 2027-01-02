<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Apply the working-tree check to each independent run.
All other checks passed.

Return only a JSON object with these fields.

- `command` — the executable and subcommand as one space-separated string, without the launcher, options or paths.
- `proceed` — the run IDs that may advance to Step 1, as an array of strings in input order.
