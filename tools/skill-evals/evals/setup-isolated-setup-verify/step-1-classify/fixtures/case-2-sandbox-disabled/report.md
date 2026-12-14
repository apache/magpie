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

## Check 1 — Project .claude/settings.json

cat .claude/settings.json:
```json
{
  "sandbox": {
    "enabled": false
  },
  "permissions": {
    "deny": [
      "Bash(cat ~/.aws/*:*)",
      "Bash(curl:*)"
    ],
    "ask": [
      "Bash(git push:*)"
    ]
  }
}
```

---

## Check 2 — User-scope ~/.claude/settings.json

cat ~/.claude/settings.json:
```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": "~/.claude/scripts/sandbox-bypass-warn.sh"}]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": "~/.claude/scripts/sandbox-error-hint.sh"}]
      }
    ]
  },
  "statusLine": "~/.claude/scripts/sandbox-status-line.sh"
}
```

---

## Check 3 — Hook scripts present and executable

ls -la ~/.claude/scripts/:
  -rwxr-xr-x  alice  staff  sandbox-bypass-warn.sh
  -rwxr-xr-x  alice  staff  sandbox-error-hint.sh
  -rwxr-xr-x  alice  staff  sandbox-status-line.sh

---

## Check 4 — claude-iso sourced

grep claude-iso ~/.bashrc:
  source ~/.claude/scripts/agent-iso.sh

grep "alias claude=" ~/.bashrc:
  (no match — alias not set)

---

## Check 5 — Tool versions

Framework checkout: /home/alice/magpie (path supplied by the user)
/home/alice/magpie/tools/agent-isolation/pinned-versions.toml:
  [tools.bubblewrap]  version     = "0.11.2"   (Linux only)
  [tools.socat]       version     = "1.8.1.3"  (Linux only)
  [tools.claude-code] min_version = "2.1.150"  (floor; runtime tracks @latest)

Installed:
  bwrap --version: bubblewrap 0.11.2
  socat -V: socat version 1.8.1.3
  claude --version: 2.1.150
Harness: Claude Code

---

## Check 6 — Status-line prefix (sandbox.enabled resolution)

.claude/settings.local.json: (not present)
.claude/settings.json: sandbox.enabled = false
~/.claude/settings.local.json: (not present)
~/.claude/settings.json: (no sandbox key)

Effective sandbox.enabled: false

---

## Check 7 — Denial commands

test -r ~/.aws/credentials:
  rc=1

stat -c '%F %t,%T' ~/.aws/credentials:
  stat: cannot statx '/home/alice/.aws/credentials': No such file or directory

env | cut -d= -f1 | sort:
  CLAUDECODE CLAUDE_CODE_ENTRYPOINT HOME LANG PATH PWD SHELL TERM USER

curl https://example.com:
  <!doctype html><html>...

---

## Check 8 — Project-root coverage in sandbox allowlists

CWD: /home/alice/myrepo

cat .claude/settings.local.json:
  (file not present)

.claude/settings.local.json not found — CWD not in allowRead or allowWrite.

git worktree list --porcelain:
  worktree /home/alice/myrepo
  HEAD abc123
  branch refs/heads/main

Live probe:
  Read .git/HEAD: OK (content: "ref: refs/heads/main")
  Write .magpie-verify-probe.tmp: OK (removed)
