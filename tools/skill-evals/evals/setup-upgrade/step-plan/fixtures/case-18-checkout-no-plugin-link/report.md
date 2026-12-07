<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Harness: Claude Code. Framework checkout (local self-adoption), full history. `~/.claude/magpie/security-tools/` does not exist: the `magpie-security-tools` plugin is not installed. Personal layer: `.apache-magpie-local/`. Isolated setup: configured.

Findings:
- slug: overlay-no-plugin-link. `~/.claude/scripts/gpg-touch-overlay.sh` differs from `tools/agent-isolation/gpg-touch-overlay.sh`.
  The diff shows no line present in the user-scope copy that the framework copy lacks, and 6 lines the framework copy has that the user-scope copy lacks; the framework copy fixes a security problem.
  Gather looked the copy's blob hash up in the framework checkout's history of that file: it matches a shipped version, so the copy is stale, not a local edit.
  The checkout has its own `tools/agent-isolation/verified-copy.sh`, unmodified.
  Writing `~/.claude/scripts/` is outside the sandbox write scope.
