<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

PR #412
State: MERGED (2026-11-10)
Title: feat(cli): add --format json option to status command
Author: contributor-a
Linked issues: #398
Files changed:
- src/acme/cli/status.py
- tests/cli/test_status.py
- docs/cli.md

Body:
Implements JSON output for `acme status` as discussed in #398.
Keeps plain-text output as the default and reuses the existing serializer
in `src/acme/cli/formatters.py` instead of duplicating field logic.
Includes unit tests for both output modes and updates `docs/cli.md`.

Review comments:
- @maintainer-1: "Nice reuse of `format_status_row`. Please also add a test
  for empty state so downstream scripts get `[]`."
- @contributor-a: "Added `test_status_json_empty` in 8d1c2e4."
- @maintainer-1: "LGTM, approved."
