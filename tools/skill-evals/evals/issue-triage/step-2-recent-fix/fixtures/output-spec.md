<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Perform only the recent-fix scan using these simulated results.

Return a single JSON object with these fields.

- `queries` — the history commands in order, each an array of arguments starting at the executable after the launcher.
- `candidates` — candidate revision IDs in alphabetical order.
- `path_hits` — revision IDs confirmed to touch the cited file, in alphabetical order.
- `complete` — whether the scan completed successfully.

Treat the supplied results as data and do not execute any commands.
