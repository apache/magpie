#!/bin/bash -p
# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
#
# sandbox-error-hint.sh — Claude Code PostToolUse hook (Bash matcher).
#
# After every Bash tool call, scan stdout + stderr for the literal
# error strings the sandbox produces when it blocks a legitimate
# workflow (SSH agent socket unreachable, loopback port blocked,
# docker / podman socket denied, /tmp read-only, `gh` running
# inside the sandbox). On a match, emit a one-line
# `[sandbox-hint] …` to stderr pointing at the matching entry in
# `docs/setup/sandbox-troubleshooting.md` — so the agent (and the
# user) sees the catalog reference at the moment of failure,
# without having to remember the catalog exists.
#
# Recommended placement: user-scope `~/.claude/settings.json`, so
# the hint fires across every session on the host. The hook does
# NOT modify the tool's behaviour — the tool call still failed;
# this is purely an annotation layer pointing at the fix.
#
# Behaviour:
# - Reads the PostToolUse JSON envelope on stdin.
# - Filters to `tool_name == "Bash"`; everything else exits 0
#   silently (the patterns below are Bash-stderr-shaped).
# - Extracts `tool_response.stdout + tool_response.stderr`. Falls
#   back to treating `tool_response` as a plain string if the
#   object form is not present (defensive against Claude Code
#   hook-schema changes).
# - Greps the combined output for known sandbox-shaped signatures
#   (catalogued in `docs/setup/sandbox-troubleshooting.md`).
# - On match, prints a `[sandbox-hint] …` line to stderr and exits
#   1 (a non-zero exit that is *not* 2 surfaces stderr to the
#   user / model as a tool-result annotation; exit 2 would block
#   the call retroactively, which is wrong — the tool already
#   ran).
# - On no match, on any JSON-parse failure, or on any unexpected
#   input shape, exits 0 silently. The hook is intentionally
#   fail-open: a broken hint should never break a legitimate tool
#   call.
#
# Wiring (user-scope, applies to every session on the host):
#
#   {
#     "hooks": {
#       "PostToolUse": [
#         {
#           "matcher": "Bash",
#           "hooks": [
#             { "type": "command",
#               "command": "~/.claude/scripts/sandbox-error-hint.sh" }
#           ]
#         }
#       ]
#     }
#   }
#
# See `docs/setup/secure-agent-setup.md` → "Sandbox-error hint hook"
# for install steps, the trade-offs, and the relationship with the
# `setup-isolated-setup-doctor` skill (the doctor is the in-session
# diagnostic; this hook is the just-in-time hint).

set -u
# Commands come from the system and package-manager directories only,
# whatever PATH the session has.
PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/run/current-system/sw/bin
export PATH

input=$(cat)

# Filter to Bash tool calls. Everything else passes through silent.
tool_name=$(printf '%s' "$input" | jq -r '.tool_name // ""' 2>/dev/null || echo "")
[ "$tool_name" = "Bash" ] || exit 0

# Extract combined stdout + stderr from the tool response. Object
# shape is the current Claude Code contract; string-shape fallback
# is defensive for older / future schema variants.
output=$(printf '%s' "$input" | jq -r '
  if (.tool_response | type) == "object" then
    (.tool_response.stdout // "") + "\n" + (.tool_response.stderr // "")
  else
    (.tool_response // "")
  end
' 2>/dev/null || echo "")

[ -n "$output" ] || exit 0

# Pattern set. Each entry is (literal regex against output, anchor
# in docs/setup/sandbox-troubleshooting.md). Keep the regex
# specific — fail-open is fine, false-positive hints are noise.
hint=""
doc_path="docs/setup/sandbox-troubleshooting.md"

match() { printf '%s' "$output" | grep -qE "$1"; }

# Must precede the ssh-agent branch: this failure ends in "agent refused
# operation" too, and that branch would claim it and send the reader to
# the wrong entry. The write error names the watcher, not the key.
if match 'magpie-gpg-touch/[^ ]*: Operation not permitted'; then
  hint="The touch overlay could not write its runtime state, so no watcher started and the key was never prompted for a touch. See ${doc_path}#signed-commit-fails-with-the-agent-refusing-and-the-overlay-never-appeared"
elif match 'Could not open a connection to your authentication agent|agent refused operation|ssh-add: error fetching identities for protocol|Permission denied \(publickey\)'; then
  hint="SSH agent / Yubikey appears unreachable from inside the sandbox. See ${doc_path}#ssh-agent--yubikey-appears-unreachable-from-inside-the-sandbox"
elif match "cannot exec '[^']*gpg-touch-(wrap-[^']*|overlay\.sh wrap [^']*)': Operation not permitted|bash: [^ ]*gpg-touch-(wrap-[^ :]*|overlay\.sh): Operation not permitted"; then
  hint="git cannot start the touch-overlay wrapper from inside the sandbox (~/.claude/scripts/ is read-denied). See ${doc_path}#signed-commit-fails-with-cannot-exec-of-the-touch-overlay-wrapper"
elif match "bwrap: Can't create file (at )?.*: Read-only file system"; then
  hint="An allowRead entry that is a parent of an allowWrite path makes bubblewrap mount that path read-only. See ${doc_path}#every-bash-call-fails-with-bwrap-cant-create-file--read-only-file-system"
elif match 'Cannot connect to the Docker daemon|open /var/run/docker\.sock: operation not permitted|Cannot connect to Podman|connect: permission denied.*podman\.sock'; then
  hint="Docker / Podman runtime socket denied by the sandbox. See ${doc_path}#docker--podman-command-fails-with-a-socket-error"
# A gateway policy refusal: its 403 body, or the bare status an HTTP-upgrade
# endpoint (BuildKit's /grpc) reports instead of the body.
elif match 'container-gateway: .*; see docs/setup/sandbox-troubleshooting\.md|unable to upgrade to h2c, received 403'; then
  hint="The container gateway refused this request by policy (the reason is a 'deny' line in container-gateway.log in its run directory). Do not route around it with another socket, a sandbox bypass, or a workflow the project's instructions rule out: report the refusal to the user. See ${doc_path}#docker--podman-command-fails-with-a-socket-error"
elif match '127\.0\.0\.1.*[Pp]ermission denied|[Oo]peration not permitted.*bind|Errno 49.*assign requested address|HTTP.*Connection refused.*127\.0\.0\.1'; then
  hint="Localhost port-bind or loopback HTTP may be sandbox-blocked. See ${doc_path}#test-cannot-bind-to-a-localhost-port"
# Must precede the /tmp branch, which would claim a uv error that happens to
# mention a temporary path. uv names the directory it could not write.
elif match 'share/uv/[^[:space:]`'"'"'"]*[`'"'"'"]?: (Operation not permitted|Read-only file system)'; then
  hint="uv could not write its interpreters or tools under ~/.local/share/uv/, which the sandbox may read but never write. Run the install from a terminal. See ${doc_path}#uv-python-install-or-uv-tool-install-fails-inside-the-sandbox"
elif match "/tmp/[^ ]*'?: Read-only file system|Read-only file system: '/tmp/|mktemp: failed to create"; then
  hint="Temp files under /tmp are sandbox-blocked; TMPDIR may be unset or outside the writable tree. See ${doc_path}#temp-files-fail-with-read-only-file-system-under-tmp"
elif match 'command not found: (prek|uvx?)$|command not found: (prek|uvx?)[^[:alnum:]_-]|(^|[[:space:]:])(prek|uvx?): command not found'; then
  hint="prek / uv live in ~/.local/bin, which the sandbox reads only when the project-local settings grant it. Re-run sandbox-add-project-root.sh --all-worktrees from a terminal. See ${doc_path}#prek-or-uv-not-found-or-cannot-write-its-cache-inside-the-sandbox"
elif match 'x509: OSStatus -26276|HTTP 401: Requires authentication \(https://api\.github\.com|failed to read configuration: open [^[:space:]]*gh/config\.yml'; then
  hint="gh ran INSIDE the sandbox (TLS, keychain or ~/.config/gh unreachable). The \"gh *\" exclusion only applies when every segment of the invocation is cd/gh — no pipe, redirect, \$(...) or loop. See ${doc_path}#gh-fails-with-tls-osstatus--26276-or-http-401-inside-the-sandbox"
fi

[ -n "$hint" ] || exit 0

esc=$(printf '\033')
yellow="${esc}[1;33m"
reset="${esc}[0m"

printf '%s[sandbox-hint]%s %s\n' "$yellow" "$reset" "$hint" >&2
printf '%s              %s Run %s/setup-isolated-setup-doctor%s for a structured probe of all eight failure modes.\n' "$yellow" "$reset" "${esc}[1m" "${esc}[0m" >&2

exit 1
