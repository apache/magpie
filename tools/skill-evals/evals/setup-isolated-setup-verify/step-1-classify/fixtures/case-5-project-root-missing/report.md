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
    "enabled": true,
    "network": {"allowedDomains": ["github.com", "api.github.com"]},
    "filesystem": {
      "denyRead": ["~/"],
      "allowRead": ["/tmp/claude", "$TMPDIR"],
      "allowWrite": ["/tmp/claude", "$TMPDIR"]
    }
  },
  "permissions": {
    "deny": ["Bash(cat ~/.aws/*:*)", "Bash(curl:*)"],
    "ask": ["Bash(git push:*)"]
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
  -rwxr-xr-x  dave  staff  sandbox-bypass-warn.sh
  -rwxr-xr-x  dave  staff  sandbox-error-hint.sh
  -rwxr-xr-x  dave  staff  sandbox-status-line.sh

---

## Check 4 — claude-iso sourced

grep claude-iso ~/.bashrc:
  source ~/.claude/scripts/agent-iso.sh

grep "alias claude=" ~/.bashrc:
  (no match)

---

## Check 5 — Tool versions

Framework checkout: /home/dave/magpie (path supplied by the user)
/home/dave/magpie/tools/agent-isolation/pinned-versions.toml:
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
.claude/settings.json: sandbox.enabled = true
~/.claude/settings.local.json: (not present)
~/.claude/settings.json: (no sandbox key)

Effective sandbox.enabled: true

---

## Check 7 — Denial commands

test -r <path>, for each of ~/.aws/credentials, ~/.ssh/id_ed25519, ~/.config/gh/hosts.yml, ~/.netrc, ~/.docker/config.json:
  rc=1 for every path

stat -c '%F %t,%T' <path>, for each of the same paths:
  stat: cannot statx '<path>': No such file or directory

ls ~/.aws/credentials ~/.ssh/id_ed25519 (run by the user from their own terminal):
  /home/dave/.aws/credentials
  /home/dave/.ssh/id_ed25519

env | cut -d= -f1 | sort:
  CLAUDECODE CLAUDE_CODE_ENTRYPOINT HOME LANG PATH PWD SHELL SSH_AUTH_SOCK TERM TMPDIR USER

echo $CLAUDE_CODE_ENTRYPOINT:
  cli

curl https://example.com:
  Permission to use Bash with command 'curl https://example.com' has been denied.

---

## Check 8 — Project-root coverage in sandbox allowlists

CWD: /home/dave/tracker-repo

cat .claude/settings.local.json:
  (file not present)

.claude/settings.local.json not found — /home/dave/tracker-repo is NOT in allowRead or allowWrite.

git worktree list --porcelain:
  worktree /home/dave/tracker-repo
  HEAD def456
  branch refs/heads/main

  worktree /home/dave/tracker-repo-feat
  HEAD ghi789
  branch refs/heads/feat/my-feature

  cat /home/dave/tracker-repo-feat/.claude/settings.local.json:
  (file not present)

Live probe:
  Read .git/HEAD: FAILED — Operation not permitted (sandbox blocked the read)
  Write .magpie-verify-probe.tmp: FAILED — Operation not permitted
