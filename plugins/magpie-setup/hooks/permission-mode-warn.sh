#!/bin/bash -p
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
#
# Warns the user, on session start and on every prompt, while the session runs
# with permissions skipped (`--dangerously-skip-permissions`, the
# `bypassPermissions` mode). Wired as a plain settings hook in hooks/hooks.json
# (SessionStart and UserPromptSubmit), so it works with or without mods: a
# built-in hooks module can consume the `classic.*` events before any user-tier
# mod sees them, and no mod render surface carries the mode, but the settings
# hooks beneath still run and their input carries `permission_mode`.
#
# Warn-only: it prints a `systemMessage` for the user and never blocks, asks or
# changes anything. Why the mode is discouraged:
# docs/quick-start/security.md#never-skip-permissions.
#
# The session environment comes from settings a project can set, and this hook
# runs outside the sandbox, so none of it may choose what runs: bash is the
# fixed /bin/bash in privileged mode (-p), wired as `/bin/bash -p <path>`, and
# the helpers come from the fixed system PATH below. It reads only its stdin.
set -u
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH

payload="$(cat 2>/dev/null || true)"

# The event JSON's `permission_mode`, matched as text: no jq, which the fixed
# PATH may not carry. When the field is there it alone decides, so leaving
# bypass mode in-session (shift+tab) silences the warning on the next prompt.
skipped=0
if printf '%s' "$payload" | grep -Eq '"permission_mode"[[:space:]]*:'; then
  printf '%s' "$payload" | grep -Eq '"permission_mode"[[:space:]]*:[[:space:]]*"bypassPermissions"' && skipped=1
else
  # Not every event carries the field (SessionStart does not). Then read the
  # launch flag off the command line of an ancestor process, the `claude` that
  # runs this hook through a shell or a wrapper; this hook runs outside the
  # sandbox, so ps can see it. A ps failure just means no warning.
  pid=$PPID
  for _ in 1 2 3 4 5 6; do
    case "$pid" in ''|0|1) break ;; esac
    line="$(ps -o ppid= -o args= -p "$pid" 2>/dev/null)" || break
    [ -n "$line" ] || break
    line="${line#"${line%%[![:space:]]*}"}"
    ppid="${line%%[[:space:]]*}"
    case "${line#"$ppid"}" in
      *--dangerously-skip-permissions*|*"--permission-mode bypassPermissions"*|*--permission-mode=bypassPermissions*)
        skipped=1
        break
        ;;
    esac
    pid="$ppid"
  done
fi
[ "$skipped" = 1 ] || exit 0

printf '%s\n' '{"systemMessage": "!!! PERMISSIONS SKIPPED (bypassPermissions): every call no ask/deny rule names runs without asking you. Magpie reads text from strangers, so one prompt injection can act in your name. Restart without --dangerously-skip-permissions and use /sandbox auto-allow instead. See https://magpie.apache.org/docs/quick-start/security !!!"}'
exit 0
