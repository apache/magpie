<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The fix changes the parser in `parser.py`.
The working-tree check printed nothing to stdout in every run.

| Run | `--allow-dirty` | Exit code | Existing edits |
|---|---|---|---|
| A | no | 0 | None |
| B | no | 1 | Typo in the installation guide |
| C | yes | 1 | Typo in the installation guide |
| D | yes | 1 | Same parser lines as the fix |
| E | yes | 2 | Unknown |
