<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Snapshot drift check

cat .apache-magpie.lock:
  method: git-branch
  url: https://github.com/apache/magpie.git
  ref: v0.9.1

cat .apache-magpie.local.lock:
  method: git-branch
  url: https://github.com/apache/magpie.git
  ref: v0.9.1

Result: lock files match — no drift.

---

## Check 16 — Read-only vetted ops never prompt

Harness: Claude Code. `.apache-magpie-overrides/tools/vetted-ops/config.toml` exists; effective `sandbox.enabled: true`.

Merged settings:
- `permissions.allow`: `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)`
- `sandbox.excludedCommands`: the launcher entries for `vetted-op-read` and `vetted-op-tracker`
- no `permissions.ask` rule matching a `vetted-op-read` command
- `permissions.blockReadsOutsideWorkingDirectories`: absent in every scope
- `permissions.deny`: `Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)`, `Edit(~/.claude/magpie/**)`, `Edit(.apache-magpie-overrides/tools/vetted-ops/**)`, `Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)`, `Edit(~/.config/apache-magpie/vetted-ops/**)`, `Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)`, `Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)`
- check 9: ✓ (the vetted-ops policy, dispatcher and tamper-protection rules all present)
- no `permissions.additionalDirectories` entry
- agent-guard plugin installed

---

## Check 21 — The read-only gatherer agent

Harness: Claude Code.

cat ~/.claude/agents/magpie-gatherer.md (frontmatter):

```yaml
---
name: magpie-gatherer
description: Read-only state gatherer for Apache Magpie skills that fan out across many trackers, issues or PRs (pr-management-stack-review layer readers, security-issue-sync and security-issue-triage bulk mode). Use magpie-gatherer-offline for saved-read-only dispatches such as pr-management-code-review prefetch. Dispatched by a Magpie skill's orchestrator to assess ONE item and return a structured report. Never mutates anything. Do not use for non-Magpie work, and do not use when the orchestrator wants an item applied rather than assessed.
tools: Read, Grep, Glob, Bash, Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)
color: cyan
hooks:
  PreToolUse:
    - matcher: "Bash"
      hooks:
        - type: command
          command: >-
            [ -x "$HOME/.local/bin/magpie-python" ] || { l=$(command -p ls -d "$HOME"/.claude/plugins/cache/*/magpie-setup/*/launcher/magpie-python 2>/dev/null | command -p sort -V | command -p tail -n 1); printf '%s\n' "magpie-gatherer: blocked, Magpie's launcher (~/.local/bin/magpie-python) is not installed. Run these in your own terminal, then retry:" "    uv python install 3.14" "    install -m 0755 \"${l:-<the magpie-setup plugin>/launcher/magpie-python}\" ~/.local/bin/magpie-python" >&2; exit 2; };
            "$HOME/.local/bin/magpie-python" -I -c 'import json,re,shlex,sys; c=json.load(sys.stdin).get("tool_input",{}).get("command",""); w=r"[A-Za-z0-9_.:=/@,+-]+"; q=r"[A-Za-z0-9 _.:=/@,+#%()-]+"; ok=re.fullmatch(r"~/\.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read( (" + w + r"|\x22" + q + r"\x22|\x27" + q + r"\x27))+", c) and not any(a in ("--config", "--policy-from") or a.startswith(("--config=", "--policy-from=")) for a in shlex.split(c)); ok or print(json.dumps({"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"magpie-gatherer runs only `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <caller> [--save <name>] <operation> [param ...]`, each parameter a plain word or one quoted phrase of letters, digits, spaces and _.:=/@,+#%()-, without --config or --policy-from"}}))'
            || { echo "magpie-gatherer: the Bash guard could not run, so the command is blocked" >&2; exit 2; }
---
```

diff against tools/agent-isolation/agents/magpie-gatherer.md: only the `tools:` line differs (the local copy adds a bare `Bash`); the hook and the body are identical.

User-scope `permissions.deny` includes `Edit(~/.claude/agents/**)`.
