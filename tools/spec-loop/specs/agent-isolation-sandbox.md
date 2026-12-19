<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Agent isolation / layered sandbox
status: stable
kind: feature
mode: infra
source: >
  MISSION.md § Privacy, security and supply-chain integrity ("Clean-
  environment wrapper", "Layered sandbox by default", "Pinned, reviewed,
  signed dependencies"). Implemented in tools/agent-isolation/,
  tools/agent-guard/, tools/permission-audit/, tools/egress-gateway/,
  the setup-isolated-setup-* skills, and .claude/settings.json.
acceptance:
  - The reference setup uses an OS-level sandbox with default-deny
    filesystem reads and network egress; runtime-specific exceptions
    are documented in the adapter and this spec.
  - Credential-shaped env vars are stripped before the agent execs.
  - State-mutating shell calls (git push, every gh write subcommand,
    each listed explicitly, and every write-shaped `gh api` call) require
    a confirmation prompt; read-only gh subcommands and plain `gh api`
    GETs do not; secrets/cred files are deny-read.
  - The reference `permissions.allow` set of read-only entries ships to
    adopters with `deny` and `ask`, and drift in it is reported like any
    other settings drift.
---

# Agent isolation / layered sandbox

## What it does

Runs reference agent invocations inside a layered sandbox so that even a
successful prompt injection cannot read credentials or reach a
non-allowed host. The fallback when prompt engineering fails is the OS
saying "no".

Antigravity CLI (`agy`, which replaced Gemini CLI) sandboxes terminal commands rather than the whole process.
Its profile is user-scope, like the Claude Code reference setup:
`~/.gemini/antigravity-cli/settings.json` sets `enableTerminalSandbox`,
a `toolPermission` that keeps approvals (`request-review`, `proceed-in-sandbox` or `strict`, never `always-proceed`),
`allowNonWorkspaceAccess: false`, and `permissions.allow` / `ask` / `deny` rules
(`command(…)`, `read_file(…)`, `write_file(…)`, `read_url(…)`, `mcp(…)`; deny wins over ask over allow).
On macOS the sandbox is a Seatbelt profile. In 1.5.23 it hides the home directory by default: an observed probe on `agy` 1.5.23
could read `~/.gitconfig`, but not `~/plain-note.txt` or files under `~/Documents`; it could not list `~/.ssh` or write under `$HOME`,
and reached only hosts on the proxy allowlist (a non-listed host returned `403`). An earlier 1.3.6 probe hid only sensitive paths and had no DNS.
Domains allowed by `read_url(…)` join the sandbox's outbound allowlist.
The sandbox covers terminal commands only: native file tools are governed by the permission rules,
and the model, web tools, hooks, and MCP servers run outside it.
See `docs/adapters/harnesses/antigravity.md`.

Pi ships no approval prompts and no sandbox, so Magpie supplies both in a user-scope Pi extension
(`tools/agent-isolation/pi/magpie.ts`), installed with the skills by one `pi install git:github.com/apache/magpie`
through the root `package.json` (`pi` key); it reads no project configuration, so a repository cannot weaken it.
Its rules are derived at load time from the Claude Code baseline (`tools/sandbox-lint/expected.json`, by `policy.ts`):
deny > ask > allow for bash, asked commands refused without a UI, native reads of credential paths (Pi's own `auth.json` included) and `.env` files refused,
and native writes of those, agent settings, Pi's own configuration and git directories refused too,
except the personal layer and `info/exclude` in a git directory.
Paths are compared with symlinks and macOS's alternate spellings resolved; a path that exists but cannot be resolved is refused.
A native write outside the working folder asks for one place: it is refused when the path's spellings lead to different ones, checked again after the approval, and handed to Pi as the approved path.
Bash runs in `@anthropic-ai/sandbox-runtime` (pinned) with the baseline's `denyRead` / `allowRead` / `allowWrite`,
domain allowlist and credential-variable denies, plus the baseline's `Read()` denies as Claude Code applies them,
so `cat .env` fails there as the native read does (Goose too, #2757); only a plain-words command the baseline allows and excludes from the
sandbox (read-only `gh`) runs outside it, and bash is refused when the sandbox cannot start.
An observed probe on Pi 1.4.0 (macOS) could not read `~/.ssh` or write under `$HOME`, could read `~/.gitconfig`,
reached `api.github.com` but not `example.com`, and saw an empty `$GH_TOKEN`.
See `docs/adapters/harnesses/pi.md`.

Goose ships no sandbox, and its hooks can allow or block a tool call but cannot wrap one, so Magpie isolates the
whole process: `agent-iso goose` runs `tools/agent-isolation/goose/launch.ts` from the per-user plugin
(`goose plugin install https://github.com/apache/magpie` into `~/.agents/plugins/magpie/`), which runs Goose inside
`@anthropic-ai/sandbox-runtime` with `GOOSE_MODE=approve`, so Goose asks before every tool call.
The sandbox settings (`goose/settings.ts`) are the Claude baseline's, plus Goose's data, state and cache
directories, the plugin (read-only) and the model provider's API host; `~/.config/goose` is read-only inside and
`secrets.yaml` unreadable, so the provider key comes in through the environment.
The plugin's root `hooks/hooks.json` runs `goose/hook.ts` before `shell`, `write`, `edit`, `tree`, `analyze`,
`load` and `read_image`: agent-guard (`--goose`) and the baseline's deny rules through the shared `policy.ts`,
and, outside approve mode, a block on what would have needed approval; the hook fails closed.
The sandbox runtime comes from an `npm ci` of the committed lockfile into the plugin, which
`goose plugin update` removes; the launcher refuses to start without it.
An observed probe on Goose 1.56.0 (macOS) could not read `~/.ssh`, write under `$HOME` or append to Goose's
`config.yaml`, reached `api.github.com` but not `example.com`, saw an empty `$GH_TOKEN`, and had the hook deny
a `--no-verify` commit, `curl`, a `load` of `~/.aws/credentials` and a write of Goose's `permission.yaml`.
See `docs/adapters/harnesses/goose.md`.

Junie CLI's Early Access `PreToolUse` hook invokes `agent-guard --junie` for `Bash`, `Read`, `Write`, `Edit` and `apply_patch`.
The adapter fails closed on malformed events, applies the shared shell deny rules, and denies documented file-path operations on credential paths, `.env` files and Junie configuration, resolving symlinks before the check.
Those path checks are not race-free OS restrictions and do not constrain unmatched operations.
The host-side hook uses the trusted `~/.local/bin/magpie-python` launcher and a reviewed, versioned guard copy under `~/.local/share/apache-magpie/junie/agent-guard/`, protected by the global Junie sandbox's `denyWrite` rule; updates stage a new copy rather than overwrite the active one.
The `agent-iso junie` launcher strips inherited credential-shaped variables and requires `~/.junie/sandbox.json` to deny credential reads without overlapping explicit `allowRead` exceptions, protect user/project configuration and staged guard writes, and set `network.unrestricted` to `false` without wildcard domains.
It forces `junie --sandbox` on macOS and Linux.
It takes the nearest directory with a `.git` at or above the launch directory as the project root, not the one git reports, and the launch directory itself when there is none or it holds the home directory (#3463).
This is not whole-process isolation: Junie excludes hooks and MCP servers from its sandbox, native-read enforcement is unverified, and the adapter does not provide a Magpie confirmation gate for ordinary `git push`; keep Brave mode at `Off` and do not allowlist writes while an SSH agent is reachable.
The standalone Junie IDE plugin is a separate runtime and is not covered.
The isolated-setup install, update, verify and doctor skills route Junie CLI to its own lifecycle rather than the Claude-specific procedures.
Install proposes user-scope merges for approval; update reports drift without applying it; verify and doctor distinguish static checks from live results and leave untested behavior unverified.
See `docs/adapters/harnesses/junie.md`.

## Where it lives

- `tools/agent-isolation/` — the harness (clean-env wrapper +
  sandbox profiles).
- `tools/agent-isolation/agents/magpie-gatherer.md` — the read-only
  Claude Code agent `pr-management-stack-review`'s layer readers and the
  `security-issue-sync` / `security-issue-triage` bulk-mode subagents fan out
  into where it is installed (the orchestrator reads the mail and runs the
  local-clone checks first and inlines them): no write tool, no MCP tool,
  `vetted-op-read` as its only Bash, enforced by a frontmatter `PreToolUse`
  hook that denies any other command, chaining, redirection, `--config` and
  `--policy-from`,
  and admits `--save` and quoted phrases as `vetted-op-read` does
  (`tools/agent-isolation/tests/test_gatherer_agent.py`). Installed
  at user scope by install Step V.2 (a plugin agent's hooks are ignored)
  with `Edit(~/.claude/agents/**)` denied, kept read-only by verify check
  21, diffed by update; the secure-setup fingerprint counts its Markdown.
- `tools/agent-isolation/agents/magpie-gatherer-offline.md` — code-review prefetch over parent-supplied reads, with only `Read`, `Grep` and `Glob`, no Bash, MCP, web, write or nested-agent tool and no hooks.
  Install, verify and update cover this user-scope copy too; without the grant, prefetch stays in the parent (#2580).
- `tools/agent-isolation/gpg-touch-overlay.sh` (+ the two window
  scripts) — the hardware-key touch overlay: a window on screen while a
  signing key or ssh authentication key with a touch policy blocks
  waiting for a touch. Two entry points: `arm` /
  `disarm` as a `PreToolUse` / `PostToolUse` `Bash` hook around the
  agent's git commands — with `disarm` also on `PermissionDenied` and
  `PostToolUseFailure`, because `PreToolUse` fires before the
  permission prompt and a command that never runs would otherwise
  leave its watcher armed until `MAX_WAIT`, raising the window for an
  unrelated signature; no event fires for a call another hook blocks or
  the operator rejects, so the watcher also ends itself when the
  session (or subagent) transcript records an error result for its tool
  call — and `wrap` as git's own signing program and ssh
  command (`gpg.ssh.program` / `gpg.program` through an argument-free
  `gpg-touch-wrap-<program>` symlink, `core.sshCommand … wrap ssh`) for
  the commits and pushes the operator makes by hand — no git hook type
  sits at the right moment for those. The hook arms on any command that
  can reach the key, which is broader than signing: every git
  subcommand that signs or opens an ssh remote, and the key consumers
  git never sees — `ssh`, `scp`, `sftp`, `rsync`, `gpg` and the ssh
  signer invoked directly. Arming is deliberately over-broad because
  the *window* is what a false positive would cost, and the watcher
  shows none until something has actually blocked on the key for
  longer than the grace. `wrap` reaches those same non-git consumers
  through an optional shim directory on `PATH`: the script dispatches
  on its own basename for a key command's name, not only for
  `gpg-touch-wrap-<program>`, and resolves the real program by walking
  every `PATH` match and skipping the one that resolves back to
  itself. That self-skip is load-bearing twice over — it is why a
  wrapped git does not chain into a shim, and why the lookup must fail
  with 127 rather than fall back to the bare name, which on a `PATH`
  holding the shim re-execs the script indefinitely. Each is a signing
  context that
  owns its own watcher, registered under `owners/` and keyed by the
  harness session and tool-call ids the hooks carry or by the
  wrapper's pid, so a
  context can only ever tear down the watcher it started, and a
  command that ends leaves its parallel siblings watched. A registration
  counts only when both its pids are plain decimal numbers above 1, and a
  pid is signalled only when `ps` shows it to be this script's watcher under
  this user; otherwise the registration is just removed. A hook's watcher
  leaves when its registration no longer names it, so a disarm works where
  `ps` may not run. The window's `python3` comes from `PATH` by the
  launcher's lookup rule. A command
  armed while a sibling waits starts from the lowest agent-connection
  count any live sibling of its session started from, since its own
  count would include that sibling's connection. A command sent to the
  background ends its tool call at launch, with a `backgroundTaskId` in
  the payload and no later hook, so its `disarm` leaves the watcher to
  end by itself after two minutes, and never while an operation still
  waits on the key. A harness that sends
  no tool-call id gets one context per session. A context
  whose owner process is gone is swept by the next `arm`. Never two
  windows for one signature: inside an agent session (`CLAUDECODE=1`)
  the wrapper only runs the program and the hook's watcher shows the
  window, and across contexts the window is leased by a symbolic link that
  appears with its holder's pid as its text, so only one watcher draws
  it, and only one can take over the lease of a watcher that died (#3492). The window says what the touch is for and the
  directory it happens in, so a touch is never given to the wrong one of
  two waiting contexts: `arm` records the command and directory from the
  hook payload and `wrap` from its own `$PWD` and argv, into a per-owner
  file under `context/` keyed like the registration, and the signing
  wrapper adds the object git hands the signer (a commit's subject, a
  tag's name, a push certificate) beside it. Standing aside, it adds it
  to the session's one armed command, and to none when several are
  armed, since it cannot tell which of them signs. The window never shows the command line:
  `gpg-touch-overlay-describe.py` turns those into one sentence (which
  commit on which branch in which repository, what is pushed to which
  remote and where it points, a force-push, a deletion, a vetted push
  to a pull request), and an unrecognised command gets a generic line.
  The signed object reaches the real signer byte for byte: gpg's stdin
  is read into memory and passed on through a pipe, never through a file,
  and input that is not read or passed on whole fails the signature rather
  than signing something else. The watcher holds the context's id
  and re-reads its file each time it raises the window, which is what lets a
  second command arming into an already-watched context replace the
  text without a second watcher. A password in a URL is masked before
  it is written; nothing else is, and the window is full-screen. That
  registry, the context files, the lease, and the watcher's
  pid and log files live in `$XDG_RUNTIME_DIR/magpie-gpg-touch`, else
  `${XDG_CACHE_HOME:-$HOME/.cache}/magpie-gpg-touch` on a platform that
  sets no `XDG_RUNTIME_DIR`. The fallback has to be per-user rather than
  `/tmp`, which is world-writable and outside the reference
  `allowWrite` — a sandboxed signed commit died there at
  `watcher.pid: Operation not permitted` before any watcher started —
  and it has to be stable across contexts rather than `$TMPDIR`, which
  differs between the agent's hooks and a terminal `git` and would give
  two contexts two registries that cannot see each other.
  Sandboxed commands can write that folder, so its content is not trusted:
  a change is made only from inside the folder it is made in, after the
  kernel confirmed where that is, files are created exclusively and renamed
  into place, and names and pids read there are checked before use.
  The script's own commands come from a fixed list of system and
  package-manager directories; only the program `wrap` runs is found on the
  caller's `PATH`, and gets that `PATH`.
  The watcher's debug log is on only when `MAGPIE_GPG_TOUCH_DEBUG` is set
  (a marker file in the runtime directory no longer has any effect), set in
  the harness's own environment to reach the watcher a hook spawns, and it
  records a fixed list of environment variables — the display and session
  variables the window depends on and `CLAUDECODE`,
  `CLAUDE_CODE_SESSION_ID` and `CLAUDE_SESSION_ID` — never a name pattern (#2754).
  The hook-side owner is the harness process, not the hook's parent:
  Claude Code on Linux runs a hook through `sh -c`, which exits the
  moment the hook returns, so `arm` walks up past intermediate shells
  to the first non-shell ancestor and records that — otherwise the
  watcher's parent-liveness check ended the watch before the key ever
  blocked (#1365).
  On macOS the window closes when its application loses activation
  (`<Deactivate>`, bound after a short grace because activation itself
  churns focus) rather than re-grabbing the keyboard: the overlay
  never traps the screen, since the key still has to be touched for
  the command to go through (#1325). The macOS window takes
  `SIGTERM` / `SIGINT` / `SIGHUP` back from Aqua Tk right after the root
  window exists, so the watcher's close signal only sets the flag
  `watch_for_stop` polls; Tk's own handler called `Tcl_Exit` inside the
  signal and could deadlock the window mid-redraw until force-quit, and a
  regression test pins the ordering (#1376). Visibility never depends on
  activation, which macOS 14 made cooperative: a watcher started in the
  background can be refused it, so every window is ordered front with
  `orderFrontRegardless` at a level above other windows and joins all Spaces
  (including a full-screen terminal's), and activation is only asked for
  with `activate`, falling back to the deprecated
  `activateIgnoringOtherApps:`; a refusal costs the keyboard, not the
  window (#1697).
  Under Tk 9 (uv's managed Python ships it) Aqua applies
  `overrideredirect` only when the window is mapped again, so the window
  is withdrawn and shown once after `overrideredirect` and its
  screen-sized `geometry`, before it first reaches the screen; never the
  `plain` MacWindowStyle, under which Tk 9 ignores every size request and
  the window stays at its default 200x200 (#3178).
  A hook watcher, which has no wrapped signer to go by, counts a signature
  only for a process of the same user named `gpg`, `gpg2` or `ssh-keygen`
  whose command line signs (`--sign`, `--detach-sign`, `--clearsign`, a
  key certification, a short-option cluster holding `s` or `b`, or
  `ssh-keygen -Y sign`); one that verifies, lists keys or reads the card
  never reaches the key and draws no window. A command line that cannot
  be read while the process lives counts as signing. The names are a
  test seam (`MAGPIE_GPG_TOUCH_SIGNER_NAMES`): the suite's look-alike
  signers run under names no real watcher looks for, and skip before
  starting where `pgrep` cannot list processes.
  When scdaemon.conf sets `log-file` and `debug ipc` (or the `basic` or
  `advanced` level), every watcher reads scdaemon's request log instead
  of processes and sockets: a `PKSIGN`, `PKAUTH` or `PKDECRYPT` request
  the card holds past its `NEEDPIN` inquiry (or with none asked) is the
  operation, and an open `NEEDPIN` inquiry is the PIN prompt; a
  request's `OK` or `ERR` ends it. The log is used only after the
  watcher's `SCD GETINFO pid` question, which touches no card, shows up in
  it within a second; a scdaemon still on its old settings leaves the
  heuristics in place. A line still being written is left for the next
  poll, and a log that got shorter starts over.
  An ssh authentication has no signer process to watch, so the watcher
  sees it as the agent socket holding more connections than a baseline.
  That baseline is counted by `arm` (when the command uses `aut`) and by
  `wrap` (for a program that does not sign) before the command can start,
  and handed to the watcher in `MAGPIE_GPG_TOUCH_BASELINE`: counted in the
  background watcher it raced the command, and an ssh that connected
  first was counted into its own baseline and blocked with no window
  (#3179).
  An operation that reaches no slot with a touch policy draws no window
  at all: before anything signs, `arm` and `wrap` read the signature and
  authentication slots' touch policies from the `uif:` record of
  `gpg --card-status --with-colons` (never `ykman`, which needs PC/SC,
  denied in the sandbox, and contends with scdaemon for the card),
  cached per slot, and start a watcher only when a slot the operation
  uses is not `off` (#1715). The slot comes from the repository the
  command runs in (a leading `cd` or `git -C` included): an OpenPGP
  signature uses `sig`, an ssh signature and every ssh connection use
  `aut`, a FIDO2 (`sk-`) signing key always asks, an x509 signature
  reaches neither, and a commit in a repository that does not sign
  (`commit.gpgsign` / `tag.gpgsign`, `-S`, `--no-gpg-sign`) reaches no
  slot; `wrap` takes the slot from the program git runs.
  `cached`, any other value, an unknown policy (no card, no gpg, no
  `uif:` record) and an unknown signing setup keep the window.
  A dismissal (Esc or a click) answers one signature only: its marker
  names the signer processes it was made for, stops counting when one of
  them ends or an unnamed signer starts, and never lasts past
  `DISMISS_TTL_MIN`, so the next signature asks again even while other
  sessions stay armed. Wrapped and hook watchers name the same real signer
  PID; the wrapper retains its own PID for watcher ownership. A failed child
  PID publication falls back to the owner, costing an extra reminder rather
  than hiding a touch. An empty ssh-authentication dismissal is cleared when
  the watcher observes the authentication end, under the shared window lease;
  a nonempty signer dismissal is preserved (#1834).
  A window that closed unanswered (it lost the keyboard and exited with
  `OVERLAY_UNANSWERED`, could not be drawn, or crashed) is no dismissal and
  is shown again after `RESHOW_DELAY` while the signature still blocks
  (#1832).
  Inside a Claude Code session (`CLAUDECODE=1`) the wrapper stands aside
  only while a hook-armed watcher for that session
  (`CLAUDE_CODE_SESSION_ID`) is actually alive: a command the user types
  with the `!` prefix sets the same variable but fires no hook, so the
  wrapper draws the window itself (#2218).
  The matcher arms for every git that can reach the key — global options
  with quoted values, git or ssh named by path or passed to a shell as a
  string, remote-talking subcommands beyond fetch and push (`lfs`,
  `archive --remote`, `subtree`, `svn`, `maintenance prefetch`), and the
  `gh` commands that run git over ssh (#1833).
  A definite answer is cached in the runtime directory for ten minutes,
  but an `off` only for one, so a policy turned on since is honoured on
  the next burst of commands (#1723). The
  git the agent runs reads the same global config, so the wrapper's
  two files are a `sandbox.filesystem.allowRead` grant of their own
  (nothing wider under `~/.claude/`), or every sandboxed signed commit
  fails with `cannot exec`. Installed by `setup-isolated-setup-install` Step K,
  checked by `setup-isolated-setup-verify` check 10. Capability:
  `substrate:sandbox`.
- **Hardware-key touch policy** (the recommendation Step K proposes and
  check 10 reports against). The touch goes on the slot that **signs**,
  never on the ssh transport alone: a touch on every fetch and pull is
  a prompt on a read, and a push is already gated by the `git push`
  ask rule and carries only commits signed with a touch. Which slot
  signs follows `gpg.format`: with OpenPGP signing (unset or
  `openpgp`) it is `sig`, recommended `cached`, and `aut` is
  recommended `off`; with `gpg.format=ssh` the signature is made by the
  key `ssh-add -L` lists, so `aut` is the signing slot and must stay
  `cached` — the skill never proposes turning it off there, and states
  once that the transport then pays the touch too (OpenPGP signing or
  an https remote avoids it) — while `sig` signs nothing and is left
  alone. `cached` (a touch honoured for 15 seconds) rather than `on`,
  and never `fixed` / `cached-fixed`, which cannot be undone without
  deleting the private key (#1367). Touch on push only is the
  operator's opt-in alternative, set up in Step K's first sub-step
  alongside the signing format: OpenPGP signing with `sig` `off` and
  `aut` `cached`, valid only with every ssh remote fetching over https
  and pushing over ssh, so reads never wait; Step K states once that
  commits are then signed without a touch and that an https push with a
  writable stored credential bypasses the key, and check 10 reports it
  as the chosen setup, with an ssh fetch URL as a warning.
- `tools/agent-guard/` — deterministic pre-execution guard dispatcher
  (`stdlib`-only). Wired as a `PreToolUse` hook (Claude Code) or a
  plugin supporting both OpenCode V1 (`tool.execute.before`) and V2
  (`setup(ctx)` plus `ctx.tool.hook("execute.before", ...)`) (OpenCode,
  `tools/agent-guard/opencode/plugin.js`, symlinked from the framework
  checkout; it runs the engine through the `runGuard` helper of
  `tools/agent-isolation/pi/guard.ts`, found from its real path, and a copied
  plugin that cannot load the helper blocks every `bash` or `shell` call,
  #2660), with an `--antigravity` adapter for
  Antigravity CLI's `PreToolUse` event on `run_command` (registered user-scope
  in `~/.gemini/config/hooks.json`; it answers `{"decision": "deny", "reason": …}`
  on stdout), a `--grok`
  adapter for Grok Build's `PreToolUse` event, and a `--copilot` adapter
  for Copilot CLI's `preToolUse` event (wired in `.github/hooks/magpie.json`,
  #1560), which also allows one simple read-only command (`gh` reads,
  `git status/diff/log`, GET-only `gh api`, `vetted-op-read`) so reads never
  prompt and leaves anything else to Copilot's own permission flow;
  a line with a glob character (`*`, `?`, `[`) is left to that flow, and
  `vetted-op-read` matches only its exact launcher form
  (`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <name> <operation>`,
  with an optional `--save <file>` or `--dry-run` before the operation and
  no option after it) with the launch words unquoted (#2718); and a
  `--junie` adapter for JetBrains Junie's Early Access `PreToolUse` hook
  (`~/.junie/config.json`, #1666; guide in `docs/adapters/harnesses/junie.md`), which blocks with exit `2` and a
  `decision` JSON, the one signal Junie honours, because Junie ignores the
  Claude-shaped `hookSpecificOutput` deny; and a `--freehand` adapter for
  Microsoft Freehand's user-only `pre_bash` hook (`~/.freehand/config.json`,
  #3014; guide in `docs/adapters/harnesses/freehand.md`), which shares the
  `{"command", "cwd"}` transport of `--opencode`, writes the deny reason to
  stdout and exits `2`, and is Freehand's only action guard since it has no
  sandbox or approval prompt; the documented hook entry exits `2`, so
  Freehand refuses every command, while `magpie-python` is missing or no
  engine is staged under `~/.local/share/apache-magpie/freehand/agent-guard/`
  (`MAGPIE_AGENT_GUARD_SRC`, when set, names another engine, #3233), and the
  isolated-setup install, update, verify and doctor skills route Freehand to
  that guide and leave the container or VM it needs to the adopter
  (#3349); inspects every shell command
  before it runs and denies the ones that break a hard framework rule,
  independent of model memory. The guard decisions live in a single
  harness-agnostic `evaluate()` core so every wired harness enforces
  an identical rule set.
  Each harness adapter is its own module under `agent_guard/harnesses/`,
  which the `cli()` router selects by flag (#2959); what only a harness
  knows (its settings, its sandbox, its configuration directory) stays in
  its module and reaches the core as an `evaluate()` argument, such as the
  `sandbox=` description only the Claude Code adapter passes or Codex's
  `extra_vetted_read_roots=`, never as a branch on the harness name, and
  the Claude Code and Codex adapters share the `PreToolUse` schema through
  `harnesses/pretooluse.py`; `tests/test_adapter_boundary.py` checks that
  adapters and core use only each other's public names (#2996).
  Git guards resolve the subcommand by walking
  past git's global options (`git -C <dir> commit`, `git -c k=v commit`,
  `git --no-pager commit`), never by a fixed argv slice, and
  `GuardContext.git_subcommand()` gives contributed guards the same
  resolution `gh_subcommand()` gives for `gh` (#1330).
  Every guard first unwraps the prefix wrappers that run their argument,
  `env` (its GNU / BSD options, clustered short flags and `NAME=value`
  assignments, which still count as inline overrides), `command -p`,
  `exec`, `nohup`, `time`, `nice`, `timeout`, `xargs`, `stdbuf`, `setsid`
  and `builtin` (each with its documented options, #2719), `coproc`, zsh's
  precommand modifiers and `repeat`, and launchers such as `sudo`, `flock`
  and `caffeinate`, until none is left, so `env git commit …` reaches the same guards as
  `git commit …`; `command -v` is a lookup and is left alone.
  `git -c alias.<name>=<value> <name>` is checked as the command the alias
  expands to unless `<name>` is a built-in git command, and an alias from
  `--config-env` is refused; an alias from the `git` or `gh` configuration is
  looked up, a `git` one in the repository the command runs in, and checked the same way,
  and refused when the line itself sets that configuration or the repository is not known,
  as is a mistyped name `help.autocorrect` would run, unless git finds a program of that name;
  a brace list among a `git` command's arguments counts as the words the shell makes of it;
  a `git` / `gh` subcommand the shell or `xargs` builds is
  refused, and so is the use of a name the line gives to either; the commands
  `find -exec`, `fd -x`, `script`, `watch`, `trap`, `su -c`, `git rebase --exec`,
  `git submodule foreach`, `git bisect run` and a project runner
  start are checked; text naming `git` / `gh` that is piped into a shell is refused; `gh` and `git` value-taking flags are stepped
  over as the tools do, and a repeated `--body` / `--title` is read at its
  last occurrence, as `gh` does (#2719). A segment
  nested past a generous depth limit, carrying an undocumented `env`
  option or another `command` flag, is marked unparsed and refused, and
  `env -S` is refused outright, because GNU env splits its string with
  escapes `shlex` does not reproduce (#1691, #1694).
  A command line is split into commands as bash splits it: on newlines
  and on control operators with or without surrounding spaces, into
  subshells, groups, command / process substitutions (also inside double
  quotes, arithmetic and `${…}`) and, past a leading reserved word, the
  command that runs; redirections stay words and `#` comments are skipped.
  A heredoc body is checked as commands when it names `git` / `gh` and is
  fed to anything but a bare `cat` / `tee`, or when a shell reads it, and its substitutions are
  checked when its delimiter is unquoted.
  Under such a delimiter the body's continued lines are joined before the closing delimiter is looked for.
  A shell's `-c` string (`bash` / `sh` / `zsh -c`), or `eval`'s arguments (after one `--`; an `eval` with an option is refused), is split and checked
  as a command line of its own, one level deep; a nested `-c` string
  naming `git` or `gh`, or building a command's name, is refused, as is a line whose quoting cannot be
  parsed when it names `git` or `gh` (after removing quotes and
  backslashes, so `g'i't` counts) or holds `$`, a backtick, a glob or
  brace character or a backslash-newline (a `$'…'` escape outside those
  the guard decodes, `\a \b \e \E \f \n \r \t \v \\ \' \" \?`, `\xHH`
  and an octal `\nnn`, or one decoding to NUL or to bytes that are not
  UTF-8, is quoting that cannot be parsed), as is one with a quote or an
  escaped substitution inside an expansion or arithmetic that shells read
  differently (#3502),
  a command substitution in quoted text is checked like any other command where a shell may evaluate that text again: inside a subscript or a compound assignment in the text, and anywhere in it when the line expands a value again (`${x@P}`, a prompt such as `PS1`, zsh's `promptsubst` and `${(e)x}`), sets `BASH_ENV` or `ENV`, puts a variable in a subscript or gives a shell text with a variable in it;
  a command in the value of `PROMPT_COMMAND`, or of zsh's `functions` and `aliases`, is checked whether it is assigned, read, set from a heredoc or given a prompt, and other quoted text stays plain text (#3520, #3559, #3618);
  or a word after a `}` that ends a group in zsh only,
  and on any line, whatever it names, a word such as `case`, `if` or `fi`, or a `{`, right after a redirection, an array or a zsh pattern is refused, as is a word after a redirection whose quoted target is empty or starts like an operator (`>'' cmd`), text written right after an array, a newline or separator before the `)` of a `case` pattern, and a `case` pattern that opens with `(` behind `time {`, `coproc {` or `function f {`, since bash, zsh and dash read these differently (#3620, #3623, #3636, #3701),
  also when the form is in a substitution of a heredoc body;
  the refusal says the line may run a guarded command when the line names none and holds no expansion,
  and so is a command that
  parses but whose name is not literal (letters, digits, spaces, `_ . / + : @ % , -`
  and a leading `~/`; `[` and `[[` aside), and redirections before the
  command name are skipped like leading assignments; each command notes
  which of its words are redirections, those written with an unquoted
  operator: an unquoted `<` or `>` (not `<(` / `>(`) ends the word before
  it unless that word is its descriptor, as does an `&` that starts `&>`,
  a `-` after `>&` or `<&` is the close bash reads and starts a new word
  (the command is checked without that word too, as zsh reads it),
  and zsh's numeric glob (`<->`) ends the word before it and is an
  argument of its own, so the guards get the words of both bash and zsh;
  the `git` and `gh` subcommand, global options and `git -C` are read
  past those redirections, and on a `git` or `gh` command a redirection
  the shells read differently (a descriptor of more than one digit, one a
  line continuation joins to its operator, `{fd}`, an empty target), or a
  `git -c alias.…` with a redirection before its subcommand, is refused;
  a `case` statement's
  subject and patterns are read as words, not command names, while its
  clauses' commands and the substitutions in its subject and patterns are
  still checked (#2720); any other line with quoting that cannot be split is one opaque
  segment no guard matches, never read as a sandbox-excluded command line
  (#2719); a heredoc body is not read as
  shell syntax unless it names `git` / `gh` and is fed to anything but
  a bare `cat` / `tee` starting its own command, in a command that
  without its heredoc bodies has no `$`, backtick, parenthesis, brace,
  `alias`, or `eval` / `source` / `.` / `hash` / `enable` as a word anywhere (after quote removal) and no non-sink heredoc, or holds a `$(…)` / backtick substitution under
  an unquoted delimiter; a `<<` inside quotes, a `#` comment, arithmetic
  or a `${…}` expansion opens no heredoc, and the delimiter is the whole
  word after quote removal; no body is stripped from a command where a
  line outside a body ends in a backslash. Per-guard `MAGPIE_ALLOW_*`
  overrides are honoured inline or from the hook's environment;
  `MAGPIE_GUARD_OFF` is read from the hook's environment only, never
  from the command line.
  `evaluate()` refuses a command it has not decided on after 25 seconds,
  below the hooks' own 30-second timeout. In Claude Code the hook covers the
  `Bash`, `Monitor` and `PowerShell` tools, and in Grok Build its
  `run_terminal_command` and `monitor` tools.
  Beyond the bundled `guards.d`, skill-owned guards are discovered in
  place, with no collection step: every `$MAGPIE_GUARD_DIRS` entry, then
  every `plugins/*/skills/*/guards` and `skills/*/guards` of the framework
  tree the engine runs from (#1757), or, on a marketplace install, where
  each plugin is cached on its own as `<marketplace>/<plugin>/<version>/`
  and there is no framework tree, the `skills/*/guards` of the family
  plugins cached beside `magpie-agent-guard`, each at the engine's own
  version, else its most recently installed one (#1762).
  A contributed guard that raises refuses the command and is named in the refusal;
  a guard file that cannot be imported is skipped.
  The option readers on `GuardContext` leave the shell's redirections out,
  step over the values of other options,
  and read a relative file from the directory the command runs in, following a `cd` earlier on the line.
  `GuardContext.private_destination(repo)` is the one way a guard widens a rule for a private destination (#3083);
  a guard never reads the trust inputs itself, and the `security-language` guard calls it instead of keeping its own copy of the rule.
  It answers true only from what the agent cannot write:
  the checkout at the hook's working directory has a `.apache-magpie-overrides/project.md` committed at HEAD (never the working tree) naming exactly one `tracker_repo`,
  that tracker's own `project.md` on GitHub names itself `tracker_repo`,
  and `repo` is that tracker or is listed in `private_repos` of the tracker's GitHub manifest (a repository's own manifest is never read, so it cannot list itself).
  `repo` must not be `apache/magpie`, an `upstream_repo` (GitHub manifest plus any the local one adds) or a fork of one outside the tracker's owner;
  GitHub must report its `visibility` as `private` (not `internal`);
  and every manifest cell used must be wholly a list of `owner/name` slugs, so a placeholder declares nothing.
  It judges only the repository it is given: the calling guard establishes that `repo` is exactly where the command acts (one explicit repository, no `GH_HOST`, `GH_REPO` or `GH_CONFIG_DIR`, nothing earlier on the line that moves the command).
  All lookups of one command, across segments and guards, share one deadline (`PRIVATE_DESTINATION_BUDGET` seconds after the first, kept below the smallest shipped hook timeout);
  at the deadline the hook stops waiting and kills the `git` and `gh` children already started, with their process group on POSIX, and no lookup starts another.
  Each answer, manifest read and manifest fetch, failures included, is kept for the rest of the command.
  Any error, timeout or missing data answers false and the guard keeps its strict rule;
  local values only widen what a guard checks, never narrow it.
  Every hook (the Claude Code / Grok plugin, Antigravity, the Grok
  template, Copilot, Codex, Freehand, and the OpenCode plugin through `pi/guard.ts`) starts the engine through the launcher, as
  `PYTHONPATH=<src> magpie-python -m agent_guard` (#2488), always the one
  installed at `~/.local/bin/magpie-python` and never one looked up on `PATH`; with no
  launcher there the hook blocks with exit 2 and prints the two
  commands that install it, and the agent-guard and vetted-ops plugins
  ship a launcher copy for that message to name.
  `sandbox-lint` accepts that launcher form for Antigravity and Codex
  beside the older engine-path form installed hooks keep.
  On Windows, `--exec` resolves the program itself: a program name whose
  last part ends in a dot or space or holds a `:` is refused, a bare name
  without an extension gets `.exe` and is looked up in the absolute `PATH`
  entries only, never the working directory, and a `.bat` / `.cmd` target
  is refused when an argument holds a character `cmd.exe` acts on (#2659).
  The engine needs Python 3.14 (`magpie-python`) and no longer re-runs
  itself under another interpreter (#2639); an older `python3` cannot parse it.
  The `no-verify` guard reads the option in every spelling git accepts,
  among combined short flags (`-anm`) or shortened (`--no-verif`).
  The `commit-trailer` guard follows the project's commit-attribution
  convention (#1385): it denies a `Co-Authored-By:` trailer unless the
  convention resolved for the repository being committed to (following
  `git -C`) is `co-authored-by`, failing closed to `generated-by` on an
  unreadable file or unknown value, with `MAGPIE_ALLOW_COAUTHOR=1` as the
  per-command override. It scans the message file a `-F` / `--file`
  names, resolved against the `-C`-adjusted directory as git does,
  alongside the command line and any `--trailer` (#1386), whose key may end in `=`
  or come from a configured `trailer.<name>.key`.
  For `-F -` it reads what the line itself pipes or redirects in;
  other standard input and a file
  that does not exist when the command starts are skipped, so a file
  written earlier in the same command line is a known limit.
  Resolution rules: `docs/setup/commit-attribution.md`.
  The `gh-jq-env` guard denies a `gh` call whose `--jq` / `-q` filter uses
  `env` or `$ENV`, or is built by the shell; only `MAGPIE_GUARD_OFF` turns
  it off.
  Every segment of a line carries its own context, not the line's:
  the directory it runs in, following a plain `cd` to a directory that exists, `env -C` and `git -C`,
  a `cd` inside an `&&` chain for the commands the chain still joins
  (a newline after `&&`, `||` or `|` continues the chain or pipeline),
  with subshells and substitutions starting where their parent is and leaving it there
  and a heredoc body a shell reads starting where that shell runs;
  unknown, never known but wrong, wherever the shell may disagree
  (a `cd` that may not run or may fail, including one followed by `||`, to a missing directory,
  or after an earlier command that may have removed its directory, beyond its own `&&` chain,
  a piped or backgrounded `cd`, everything after a backgrounded and-or list that holds a `cd`
  (zsh runs its first command in the shell itself),
  one in a group or control structure,
  a dynamic or directory-stack operand, `CDPATH`, `pushd` / `popd` / zsh's `chdir`,
  a `..` after a symlink or a non-directory, which `chdir()` and a physical `cd` take physically,
  for `git -C` any `..` in a repository-redirected command,
  for `env -C` any `..` after an earlier command that may have changed the environment,
  everything from a command whose words zsh may run as a command
  (a sole `}` after its first word, or a word other than a redirection after the `]]`
  closing the `[[ … ]]` it starts with: zsh's short `if [[ … ]] { … }` / `if [[ … ]] cmd`),
  anything after `eval`, `source`, `.`, `alias`, a function definition
  (the `function` keyword, or a word followed by `(` and `)` with only blanks, newlines or line continuations between),
  a write to zsh's function table (an assignment to `functions` or `dis_functions`, `functions`, `unfunction`,
  or, deny by default, any command but `[[`, `git`, `gh` and the other allow-listed ones
  with an argument holding `functions` anywhere, after an option letter too, or a `$` or backtick,
  or, as written, a glob or brace character outside quotes and not backslash-escaped,
  a `~` outside quotes at its start or after a `=` or `:`, or zsh's `=` at its start),
  zsh's `autoload` and `zmodload`, a zsh precommand modifier,
  `trap`, `shopt`, `enable`, `exec`, `setopt`, `unsetopt`, `emulate`, `disable`,
  or a `set` that may make `cd` physical (`set -P`, zsh's `set -w` or `chase_links`),
  or a builtin zsh reads an argument of as arithmetic, where a name may assign through its value
  (the counts of `shift`, `return`, `break`, `continue`, `exit` unless literal numbers,
  a `printf` / `print -f` format with a numeric conversion or an expansion,
  `[[`'s arithmetic comparisons, and those of a `test` or `[` holding `-t`, on anything but literal numbers,
  a `test` or `[` holding `-v`, whose operand may be an array subscript,
  an integer, float or subscripted declaration, `let`, `integer`, `float`),
  and, deny by default, everything from the first command whose command word or a wrapper in front of it
  is not a plain word as written (letters, digits and `_ . / + : @ % , -`, or `[` / `[[`;
  no quote, backslash, expansion, substitution, brace, glob or `~`, so `$x`, `${X:-cd}`, `{cd,}`, `'!'` count),
  or whose words hold an expansion other than a plain parameter (`$name`, `${name}`, `${#name}`, a special one)
  or a command substitution (zsh's `$~name` and `${(e)…}`, and `${x:=v}`, count),
  or arithmetic other than digits, `+ - * / %` and parentheses (zsh's `$a[x]` subscripts too),
  and from the first command of a subshell, group, loop, `if` or `case`
  whose redirection, here-string or heredoc holds such an expansion or a command or process substitution,
  and from a command whose unquoted heredoc body holds a command substitution,
  everything from the first command that may run a function the inherited environment exports
  (its command word, a wrapper or the command the wrapper runs, in a `-c` or `eval` string too),
  the whole line under an exported `command_not_found_handle` or an inherited `SHELLOPTS` holding `keyword`,
  and all of a shell `-c` string a startup file may run before, that is repository-redirected,
  or that holds, as written, a `$` or backtick that is not inside single quotes or a `$'…'` string and not backslash-escaped,
  a glob or brace character (`*`, `?`, `[`, `{`) outside quotes and not backslash-escaped,
  a `~` outside quotes at the start of a word or after a `=` or `:`, or zsh's `=` at the start of a word,
  as does an `eval` argument,
  as every command that makes the rest of its line unknown also makes it);
  and a `repository_redirected` flag, set when the inherited environment
  names a repository-selecting variable (`GH_REPO`, `GIT_DIR`, …),
  exports a `command_not_found_handle` or holds `keyword` in `SHELLOPTS`,
  the segment or an earlier one may run an exported function,
  the segment sets its own environment, runs behind `xargs`,
  or is a `git` with `--git-dir`, `--work-tree`, `--namespace`, `--bare`, `-c` or `--config-env`,
  or an earlier segment is not on the allow-list of commands that change neither the environment nor the repository's configuration.
  `GuardContext` exposes both as `cwd` and `repository_redirected`;
  a guard that widens what it allows from where a command runs does not widen when the directory is unknown,
  so the commit-attribution convention falls back to the default there,
  and `ctx.private_destination` and the lookups beside it read no tracker or remote from the checkout there, or where the command is repository-redirected;
  relative files a command names are read from its directory and are unreadable where it is unknown;
  `empty-rebase`, which only refuses, reads the directory the line starts in there;
  a contributed guard that raises while the directory is unknown refuses the command, naming the exception.
  Capability: `substrate:action-guard`.
- `tools/permission-audit/` — audits and atomically edits Claude Code's
  `permissions.allow[]` entries in `.claude/settings.json` and
  `.claude/settings.local.json`. Backs the `--apply-permission-audit`
  flag of `/magpie-setup:setup verify` (check 8d). Also handles OpenCode
  `permission` config via `audit-opencode`.
  An edit locks the settings file and, once the lock is granted, checks
  that the path still names the locked file (`os.path.samestat`), starting
  again on the file now there if another writer replaced it, so two
  concurrent edits never drop each other's entry; a missing file is
  created with an exclusive open (#2360).
  The edit goes to a new, randomly named file with the target's mode and
  is renamed into place; a settings file that is a symbolic link, or in a
  linked folder, is refused, and a folder swapped for a link during the edit
  is not followed.
  The new file is written in a private directory under `~/.claude`, not next to the target,
  because the project's `.claude/` is writable inside the agent sandbox and a command there could open the new file before the rename and keep writing to it afterwards;
  across filesystems the locked target is rewritten in place instead.
  `apply` takes the path unresolved and refuses a settings path whose parent directory is a symbolic link, and an `OSError`, `RuntimeError` or `ValueError` from the edit is an exit-2 message, not a traceback (#3705).
  The package has a `__main__` module, so it also runs as `-m permission_audit` without uv.
  The settings files are write-protected inside the agent sandbox, so `setup verify` never runs the apply path:
  it prints `PYTHONPATH=~/.claude/magpie/security-tools/permission-audit/src magpie-python -P -m permission_audit apply <absolute settings path> --add … --remove …` for the operator's own terminal, from the copy the `magpie-security-tools` plugin installs and never a checkout path,
  and without the plugin it prints the lines to edit by hand (#3703).
  The audit flags `Bash(gh api graphql *)`, which the settings template
  shipped until #2375. Capability: `substrate:sandbox`.
- `tools/agent-isolation/sandbox-add-project-root.sh` — writes the
  worktree's absolute path, and the absolute dev-tool paths `prek` and
  `uv` need (`~/.gitconfig`, `~/.config/git`, `~/.cache`,
  `~/.local/share/uv`, `~/.local/bin`; only the cache also writable,
  and it removes a `~/.local/share/uv` write an earlier version added,
  because uv's interpreters and tool venvs there run outside the
  sandbox; sandbox-lint rejects any write grant over that directory,
  #1785; the Python the tools require is therefore installed from a
  terminal, and the skill pre-flight's `python-missing` finding asks for
  `uv python install 3.14` when `uv python find` finds none), into each worktree's gitignored
  `.claude/settings.local.json`, through a staged copy and a final
  rename. The settings file is read once, through one open file that must be the file at the path (a link put in its place is never followed),
  and the copy is written in a private directory under `~/.claude`, not next to the target, since the project's `.claude/` is writable in the agent sandbox (#3705);
  where `~/.claude` cannot be written the helper leaves the file untouched and says to run it from a terminal.
  A rename the sandbox denies — the dispatcher runs the helper
  sandboxed on every post-checkout — removes the staged copy, warns and leaves
  the file untouched rather than aborting the remaining worktrees
  (#1812). The copy has a name that no tool loads, and the rename
  replaces a link at the destination instead of following it. The file is
  read and replaced inside one checked `.claude` directory; one swapped
  meanwhile is skipped with a warning.
  A settings file or `.claude` directory that is a symbolic
  link is skipped with a warning. The harness drops the committed
  project-scope `sandbox.filesystem` allow entries (issue #197), so the
  local file is where they take effect. It never adds the credential
  paths the committed list also names; `--no-tool-paths` limits it to
  the project root. Checked by `setup-isolated-setup-verify` check 8.
  Its git commands run with `core.fsmonitor`, `core.hooksPath`,
  `core.sshCommand`, `protocol.*` and `submodule.recurse` pinned through
  `GIT_CONFIG_*` and `GIT_NO_LAZY_FETCH=1`; with `--all-worktrees` it
  skips, with a warning, a listed worktree whose `.git` is a symlink or
  does not point directly under the repository's `<common-dir>/worktrees/`.
  A main checkout made with `--separate-git-dir` (a `.git` file naming the
  common directory itself) gets its own project root, added from the
  checkout the run starts in since git lists the git directory instead;
  it is never the trusted main checkout, so its linked worktrees get no
  inherited reads from it.
  It also adds the scratch root `/tmp/claude-<uid>`, which the skills
  read on every run, to `permissions.additionalDirectories` of the same
  file, resolved to a literal absolute path, because with
  `permissions.blockReadsOutsideWorkingDirectories` on every read outside
  a working directory asks and a glob such as `/tmp/claude-*` is listed
  but never matched (#1418). It names one host's uid, so it stays per
  host in the gitignored local file rather than in a synced user-scope
  settings file; `--no-working-dirs` skips it. Install proposes it
  (Step W), verify check 15 and doctor probe 9 report it, and update
  treats its absence as drift.
  `$HOME/.claude/magpie` (the fixed vetted-ops path) is deliberately not
  a working directory, and the helper removes it where an earlier version
  added it: the sandbox makes every working directory writable to
  sandboxed Bash, and the vetted-ops exclusions run that checkout's code
  outside the sandbox. sandbox-lint counts working directories as
  writable and fails on one covering the checkout; verify check 16f,
  doctor probe 9 (✗) and update report it. Reads of the checkout keep
  prompting under the read block, which the vetted-ops commands need off
  anyway: they spell `~` literally, which the read block cannot check, so
  install Step V.1 requires it off where vetted-ops is used (#1640; see
  [`vetted-command-surface.md`](vetted-command-surface.md)).
  With `--all-worktrees` run from a main checkout (its `.git` a real
  directory, the git environment stripped), it also adds that checkout's
  `.apache-magpie-local/`, `.claude/settings.json` and
  `.claude/settings.local.json` to each linked worktree's `allowRead`, never
  `allowWrite`, because a linked worktree inherits that personal layer and
  loads those settings first (#2372). The main checkout is never derived
  from a worktree's sandbox-writable `.git` file, so the single-worktree
  mode adds none. A path that is a symlink, or sits under one, or does not
  exist yet, is not granted, and every run, in either mode, drops an
  inherited grant whose path has since become a symlink. Between runs, the
  setup pre-flight's `machine` finding `inherited-path-symlink` reports such
  a swap in a linked worktree and hands the user the commands to check the
  link and refresh the grants, never touching the link itself.
  Capability: `substrate:sandbox`.
- Whole-user git hooks — the install skill's Step P.3 alternative to
  per-project scope: global `core.hooksPath` pointing at
  `~/.claude/git-hooks/`, in a *simple* flavour (a standalone
  `post-checkout`) or a *dispatcher* flavour (every hook name symlinked
  to `git-hook-dispatcher.sh`, which chains to per-repo `.git/hooks/*`).
  That directory sits under the read-denied home, and git treats a hook
  directory it cannot see as "no hooks", so without a read-only
  user-scope `sandbox.filesystem.allowRead` grant for it (plus
  `~/.claude-config/git-hooks/` when the hooks are symlinks into the
  sync repo, since the sandbox checks the resolved path) every
  sandboxed commit silently skips `pre-commit`, `commit-msg` and the
  rest. Install proposes the grant at Step P.3-whole-user; verify
  check 8 probes the directory from inside the sandbox (#1364). Both
  the update skill's drift check and verify check 8 recognise the
  dispatcher flavour's symlinks as its installed shape, not as drift
  or as inert per-repo hooks (#1322, #1358).
- `tools/hook-manager/` — the contract for git-hook managers under the
  secure setup, `contract:hook-manager`: a manager's
  install puts its hook in the repository's own
  `$(git rev-parse --git-common-dir)/hooks`, where the dispatcher
  chains, and its home is split — `env.<HOME>` gives sandboxed runs a
  home of their own, `Edit(<default home>/**)` is denied, and the
  dispatcher gives hooks run outside the sandbox a host-only home under
  `~/.local/share`. `registry.json` holds the adapters;
  `tools/dev/sync-hook-managers.py` writes it into
  `tools/agent-isolation/hook-manager-shim.sh` (installed as
  `~/.claude/bin/<tool>`, keyed by that name), the dispatcher and
  `sandbox-lint`, and checks the committed settings against it.
  The shim's per-adapter install strategy keeps the target local: prek
  gets `--git-dir`, and lefthook, which refuses while a global
  `core.hooksPath` is set, gets `GIT_CONFIG_GLOBAL=/dev/null` and has no
  home (#1822).
  The `lefthook-hooks-path` agent guard blocks `lefthook install --force`
  and `--reset-hooks-path` while that path is the framework's, failing closed
  behind global options and package runners (`npx`, `pnpm exec`, `yarn
  exec` / `dlx`, `bunx`, `corepack`), including a command line a runner hands
  to a shell (#1948).
  The settings template likewise denies `Edit(~/.cache/ponymail-attachments/**)`
  (#1828): the PonyMail MCP saves report attachments there from outside the
  sandbox, and a sandboxed command that could rename directories under that
  root mid-save could race the server's path checks.
  For prek the split is concrete (#1792): the settings `env` sets
  `PREK_HOME=~/.cache/prek-sandbox` for sandboxed runs,
  `Edit(~/.cache/prek/**)` keeps sandboxed commands out of the default
  home a terminal commit runs hooks from, and the dispatcher, when
  `SANDBOX_RUNTIME` is absent (a terminal commit or a bypassed one),
  points `PREK_HOME` at `~/.local/share/prek-host` and `XDG_CACHE_HOME`
  at `~/.local/share/prek-host/cache`, keeping an operator's own value
  outside `~/.cache`.
  pre-commit takes lefthook's `hide-global-config` strategy (#1820) and
  has a home the committed settings cannot carry: `PRE_COMMIT_HOME`
  reaches `os.path.realpath` unexpanded, so a `~` value would resolve
  under the session's working directory.
  The settings keep no `env` entry for it (an absolute path is per
  machine), `Edit(~/.cache/pre-commit/**)` denies the default home, and
  `sandbox-add-project-root.sh` writes the resolved sandbox home
  `~/.cache/pre-commit-sandbox` into the project-local
  `.claude/settings.local.json` for a repository that uses pre-commit —
  filling a gap only, never replacing a value the operator set there —
  and removes that value again from a repository that does not.
  Detection counts an installed hook only when it carries
  `https://pre-commit.com`, the URL pre-commit writes into its generated
  hook; a `prek` hook mentions `--hook-type=pre-commit` and would otherwise
  match.
  pnpm gets the same split without being a hook manager: a pnpm
  project's own settings `env` (never the shared template, since npm
  warns about unknown `npm_config_*` names) sets `PNPM_HOME` to a
  per-project `~/.local/share/pnpm-sandbox/<project>` (spelled `~/`,
  the only form pnpm expands), `npm_config_cache_dir` inside it and
  `npm_config_cache` (npm's own cache, which the commands pnpm hands to
  npm use instead of the sandbox-denied `~/.npm`) inside it too,
  and grants only that directory, which
  the operator creates once outside the sandbox (a grant on a missing
  directory does nothing, and `~/.local/share` is not writable). The
  virtual store stays in the project (`node_modules/.pnpm`): from one
  outside it, pnpm's global virtual store included, TypeScript's
  walk up from a package's real path never reaches the project's
  `@types/*`, so type-aware checks fail. A dependency shipping
  `.idea/codeStyles`, which the harness refuses in the project tree,
  is the project's to override (`iconv-lite` 0.6.3 → 0.7). The home
  is per project and outside `~/.cache` because `node_modules/.pnpm`
  is linked from its store (hard links on Linux), which the project's
  hooks run outside the sandbox: a shared home would let any
  project's sandboxed session plant that code. `Edit(~/.cache/pnpm/**)`
  denies the host cache, `sandbox-lint` requires the env and grant
  only for a project with a tracked `pnpm-lock.yaml` or
  `pnpm-workspace.yaml`, accepts the home only spelled exactly
  `~/.local/share/pnpm-sandbox/<project>` (or absolute, `<project>` a
  lower-case slug) with the cache exactly `<home>/cache`, and in every
  project rejects a grant over the whole `~/.local/share/pnpm-sandbox`
  and a moved store, state or virtual-store directory; the dispatcher
  unsets any pnpm directory pointing into it (and a global-virtual-store
  flag set beside it) when `SANDBOX_RUNTIME` is absent.
  Detection (a root config file, a tracked nested config, or an
  installed hook that runs the manager) decides only what a repository
  is configured with — the sandbox home its settings must carry, the
  shim, verify check 19d; the default-home deny and the dispatcher's host
  home stay on for every registered manager, because both homes are per
  user (#1819).
  `registry.json` registers prek (install strategy `git-dir-flag`),
  overcommit (`hooks-path-env`, with `install.runtime_env` so the
  dispatcher exports the same `core.hooksPath` at run time), lefthook
  (`hide-global-config`, no home), pre-commit (`hide-global-config`, home
  from the helper, #1820), captainhook (`hooks-path-env`, #1899),
  plus four
  managers with install strategy `none`, which already write to the
  repository's own hooks directory whatever the global `core.hooksPath`:
  `simple-git-hooks`, `cargo-husky`, `git-build-hook` and
  `git-code-format-maven-plugin` (#1838).
  Husky uses the no-shim `session-start` strategy: the hook relocates only
  `core.hooksPath=.husky/_` to `magpie.localHooksPath`, and the dispatcher
  chains to the current worktree's `.husky/_/<hook>` wrapper (#1823).
  Its descriptor-relative wrapper scan does not follow symlinks and refuses
  relocation on any open, scan or close error without disclosing directory entries.
  overcommit's install action is a flag, so the shim finds it and its
  registry aliases (`-i`) anywhere in argv, not only first, including
  inside a bundle of short switches (`-fi`) and as any prefix of the
  long flag (`--inst`); the
  exported run-time override reaches git commands the hook starts,
  including ones aimed at another repository, which is recorded as a
  known limitation of the strategy.
  CaptainHook's Symfony Console CLI takes global options before the command
  and resolves a prefix of it, so its adapter sets `install.match: prefix`
  (`captainhook -n install`, `captainhook inst`); `install.vendor_bin` lets the
  shim fall back to `<repository root>/vendor/bin/<tool>`, where Composer keeps
  it off `PATH`.
  Its Composer plugins install behind the shim on every `composer install` and
  `composer update`, so an install through the shim warns when `composer.json`
  leaves one enabled, and verify reports the same as ⚠.
  A `none` manager gets no shim; its worktree caveats (cargo-husky skips
  hook install in a linked worktree, the JGit plugins target
  `<worktree>/hooks`) are recorded in the README's adapter table.
- `plugins/magpie-setup/hooks/check-upgrade.sh` — magpie-setup's
  `SessionStart` hook.
  It runs outside the sandbox over a sandbox-writable tree, so it trusts
  nothing the session environment supplies: `/bin/bash -p`, a fixed `PATH`,
  and Python only from a vetted root-owned interpreter under `env -i` with
  `-I -S` (#1769, #1791, #1794).
  It also removes the stale `~/.local/share/uv` write grant (#1788) and a
  repository-level `core.hooksPath` that would skip the whole-user
  dispatcher (#1792), except that husky's exact `.husky/_` value is safely
  relocated for dispatcher chaining after its prerequisites are checked
  (#1823).
  The full contract, including the isolation warning, is specified in
  [`adoption-and-setup.md`](adoption-and-setup.md).
- `tools/egress-gateway/` — local HTTP(S) forward proxy for egress
  control. Framework tools point `HTTPS_PROXY`/`HTTP_PROXY` at it; the
  gateway rejects any connection to a host not on its allowlist before a
  socket is opened. Defence-in-depth per RFC-AI-0003: even a
  prompt-injection reaching for an arbitrary endpoint is blocked at the
  network layer. The `egress-gateway` console script takes `--host`
  (default `127.0.0.1`), `--port` (default `8899`) and `--log-level`,
  passes any other argument through to proxy.py unfiltered (a trusted
  operator's choice, outside the allowlist guarantee), and starts the
  proxy with those arguments explicitly, as `proxy.Proxy(input_args=…)`
  plus `sleep_loop()`, rather than letting proxy.py parse the process
  argv (#1774). Capability: `substrate:sandbox`.
  The allowlist check reads the whole host name: brackets hold an IPv6 literal and only a numeric port may follow, and any other text refuses the connection (#3345).
- `.claude/settings.json` — the committed floor: the `sandbox` block
  (filesystem allow/deny, the core network `allowedDomains`, the vetted-ops
  `excludedCommands`) and `permissions` (every `deny` / `ask`, the
  `vetted-op-read` pair and the adopted families' MCP tools).
- `tools/agent-isolation/claude-settings.local.template.json` — the rest of
  the framework checkout's settings (the `gh` read allows, the remaining
  exclusions, family-specific domains, personal tool paths), reconciled into
  each contributor's `.claude/settings.local.json`. `sandbox-lint` lints the
  two merged and keeps every `deny` / `ask` in the floor. Its workflow also
  runs when `.claude/settings.local.json` changes and fails while that file
  is tracked, since a committed copy would load for everyone and its
  scalars override the floor's (#1692). The floor sets
  `permissions.disableBypassPermissionsMode` to `"disable"` and sandbox-lint
  requires it, so `--dangerously-skip-permissions` and a switch into bypass
  mode both fail; the spec loop's Claude profile runs with
  `--permission-mode acceptEdits` and exact `--allowedTools` prefixes
  instead. sandbox-lint refuses
  `~/.config/apache-magpie` in `allowRead`: the Gmail OAuth token there is
  read only by the drafting MCP server outside the sandbox, and the
  template no longer grants it or the Google API hosts (#1681).
  It refuses `~/.config/gh` in `allowRead` too: `gh *` is excluded from the
  sandbox and reads its own token outside it, so no sandboxed command needs
  `hosts.yml`, and the template no longer grants it.
  A forbidden credential root is matched with its subtree, by whole path
  components, in `allowRead` and `allowWrite` alike, so `~/.ssh/id_ed25519`
  fails as `~/.ssh` does while `~/.sshx` passes; `~/` and `/` stay
  exact-match, and the Docker Desktop CLI directories are the one
  read-only exception (#2490).
  Before matching, each path drops later empty and `.` segments and folds
  a leading run of slashes, so `~/./.ssh` or `~//.ssh` is caught (#2406),
  and an entry with a `..` segment is refused rather than resolved (#2421).
  An absolute path under the home directory counts as its `~/` form, and an `allowRead` or `allowWrite` pattern that matches a credential path (`~/*`, `~/.s?h`) is refused.
  It also refuses an allow rule for every `gh` command (`Bash(gh *)`) or for a group with writing subcommands (`Bash(gh pr *)`), by name or by path, `disableAllHooks`, and `sandbox.enableWeakerNestedSandbox` (#3348).
  Because that server runs outside the sandbox, it accepts a
  caller-supplied `credentials_path` only as a `.json` file directly in
  `~/.config/apache-magpie/` or in the directory of
  `$GMAIL_OAUTH_CREDENTIALS`, reached without a symlink, so a tool call
  can neither write the refresh token where sandboxed code reads it nor
  load a planted file (#1795).
- `tools/agent-isolation/antigravity/settings.json` and `hooks.json` — Magpie's Antigravity profile templates,
  merged by the operator into the user-scope `~/.gemini/antigravity-cli/settings.json` and `~/.gemini/config/hooks.json`;
  nothing is installed per repository.
  The settings enable the terminal sandbox, keep tool approval on, deny non-workspace access,
  and carry `permissions` rules: scoped read commands allow, other commands and MCP calls ask,
  and credential/export commands and credential paths deny.
  They set `"agentMode": ""` (the Default mode), because since `agy` 1.5.7 an unset `agentMode` starts in Auto,
  which approves edits; sandbox-lint accepts only `""` or `plan` (#2407).
  The profile no longer allows `command(gh api graphql)` (#2375).
  It allows native writes to a few named directories under `~/.cache`;
  sandbox-lint reports a write allow that covers a path the Claude baseline's `Edit` rules deny.
  `gh auth status` asks rather than allows, because a prefix rule cannot hold
  it to the bare command and would also run `gh auth status --show-token`;
  sandbox-lint requires that ask rule and reports an allow whose prefix
  matches `gh auth status` unless an ask or deny rule covers it (#2755).
  The hooks file registers one `PreToolUse` hook on `run_command` that runs `agent_guard --antigravity`.
  Antigravity blocks only on exit 0 with a deny decision on stdout and ignores a non-zero exit,
  so the hook prints a deny and exits 0 when `magpie-python` is missing, when the engine is not at its `PYTHONPATH`
  (naming `agy plugin list --json`), and when the launcher or guard exits non-zero.
  `sandbox-lint --antigravity` accepts only that shipped command, with the engine path free (the same in the check and in `PYTHONPATH`)
  and deny reasons free of quotes, backslashes and control characters,
  and names another `agent_guard` entry (the retired `agent_guard/__init__.py`, a guard without the fallbacks) in its error.
  Run directly, `agent_guard/__init__.py --antigravity` prints a deny decision that tells the operator to update `~/.gemini/config/hooks.json` from their own terminal or editor, and exits 0;
  under a `python3` older than 3.14 it cannot compile and exits 1, so it fails open.
  `sandbox-lint --antigravity tools/agent-isolation/antigravity` checks the static templates;
  static checks do not establish what a live `agy` session enforces.
- `tools/agent-isolation/pi/` — Magpie's Pi extension: `magpie.ts` (permission rules, sandboxed bash tool),
  `guard.ts` (the agent-guard call) and `policy.ts` (the decisions, derived from the Claude baseline,
  tested with `node --test`). Loaded per user through the root `package.json`; never installed per project.
  The file rules cover every spelling of a path that Pi's file tools may open,
  and a name that does not exist while a similar one does is refused.
- `tools/agent-isolation/goose/` — Magpie's Goose support: `hook.ts` (the plugin's `PreToolUse` hook),
  `settings.ts` (the sandbox-runtime settings) and `launch.ts` (runs Goose in the sandbox in approve mode,
  called by `agent-iso goose`), sharing `pi/policy.ts` and `pi/guard.ts`; tested with `node --test`.
- `pi/guard.ts` runs `magpie-python -m agent_guard --pi|--goose|--opencode` with `PYTHONPATH` at the engine source
  and the shell adapters' 30-second timeout, never the system `python3`, on which the 3.14 engine fails
  to parse and the guard used to allow every command. It fails closed: a missing launcher (blocked with
  the install hint), any other spawn failure, a timeout, a signal kill, exit 2 and exit 126 or 127 all
  block (#2550).
- Skills: `setup-isolated-setup-install`, `-update`, `-verify`,
  `-doctor`. The update skill establishes the agent-guard wiring before
  diffing anything: with the `magpie-agent-guard` plugin enabled, the
  plugin's `hooks/hooks.json` registers the hook and resolves the engine
  under `${GROK_PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}` (#1516), so an absent `~/.claude/scripts/agent-guard.py`
  is the expected shape rather than drift. A present one is a migration
  candidate, not a wiring to diff: the engine runs only as a package
  (`-m agent_guard`, #2639), so a lone copy of it blocks every call
  (exit 2) with that migration in the message when run under
  `magpie-python`; under an older `python3` it cannot parse, exits 1 and
  fails open, so the entry's interpreter is part of the report. On
  either wiring a
  `git commit` carrying a `Co-Authored-By:` trailer must be denied as a
  behavioural canary (#1323).
  The install skill wires the guard only through that plugin: it proposes
  installing `magpie-agent-guard` when it is missing, never copies
  `agent-guard.py` or `guards.d/` into `~/.claude/scripts/` or adds a
  `PreToolUse` entry for it (beside the plugin that runs the guard twice),
  and proposes removing a pre-plugin copy once the plugin is on (#2521).
  The diagnostic side — the failure catalog in
  `docs/setup/sandbox-troubleshooting.md`, the `sandbox-error-hint.sh`
  hook, the doctor's live probes and the verify checks — is specified
  in [`sandbox-diagnostics.md`](sandbox-diagnostics.md).
- `docs/setup/secure-agent-internals.md` — the three-layer model.

## Behaviour & contract

The reference model is four layers, layered:

1. **Clean environment** — a wrapper strips the process env to a
   project-declared whitelist before exec (no `$GH_TOKEN`, `$AWS_*`,
   `$ANTHROPIC_API_KEY` leakage).
   `AGENT_ISO_ALLOW` explicitly names additional variables required by runtime authentication or tooling.
   It replaces `CLAUDE_ISO_ALLOW` when set, including an empty value; the legacy name remains supported otherwise.
   Unlisted variables stay stripped and values are never printed by the wrapper.
   For Kiro alone, `kiro-iso` also keeps `MAGPIE_AGENT_GUARD_SRC` (a path, not a credential): it overrides the engine the Kiro guard hook otherwise loads from the copy staged for Kiro, and the hook blocks every shell call while it has neither.
   The wrapper only rebuilds the environment: non-Claude CLIs (OpenCode, Kiro
   and the like) get no `--settings` grant and no OS-level filesystem isolation
   from Magpie unless the adopter runs a sandbox around the whole agent.
   Junie (its forced CLI sandbox) and Goose (the sandbox runtime) are the
   exceptions (#2616).
   For Claude Code the grant is the checkout's root, only when that is the
   nearest directory with a `.git` above the launch directory and does not
   hold the home directory, and with `-w` the main repo, only when its git
   directory lists the launch worktree. In a submodule `-w` adds only the
   submodule's own git directory, when it names the checkout.
   Every harness page has the operator source the user-scope copy,
   `~/.config/apache-magpie/agent-iso.sh`, copied once from a checkout
   checked against upstream, never a framework checkout, snapshot or
   cache: the shell rc runs it outside every sandbox, and those trees are
   agent-writable (#2387).
   `setup-isolated-setup-verify` check 4 fails when the shell rc sources a script
   in a checkout, a snapshot or another directory sandboxed commands can write.
   `Edit(~/.config/apache-magpie/**)` is in the user-scope deny list, the
   framework's `.claude/settings.json` and sandbox-lint's baseline.
   When sourced, the wrapper defines and aliases the supported harness
   commands (`claude`, `opencode`, `grok`, `kiro-cli` (not `kiro`, Kiro's IDE launcher), `junie`, `codex`,
   `cursor-agent`, `agy`, `pi`, `goose`, `aider` and `copilot`) to their
   `*-iso` entry points
   by default. `AGENT_ISO_EXCLUDE` and the per-harness
   `AGENT_ISO_DISABLE_<HARNESS>` variables, set before sourcing, can
   suppress selected normal-command aliases without removing explicit
   `*-iso` entry points or the generic `agent-iso <harness>` launcher.
   The sourced-mode flag that makes those entry points launch a child rather
   than `exec` is a `local` inside each sourced entry point,
   not a global: Claude Code's Bash tool replays a snapshot of functions
   and aliases that drops plain variables, so under the documented
   `alias claude=claude-iso` an agent's `claude --version` used to take
   the `exec` path and replace its own shell (#1383). The verify and
   install skills read the runtime version with `command claude --version`
   for the same reason (#1384).
2. **Filesystem + network sandbox** — Linux `bubblewrap` + `socat` SNI
   proxy; macOS `sandbox-exec`. Default-deny reads outside the tree and
   egress to non-allowed hosts.
   `sandbox.network.allowUnixSockets` is macOS-only: on Linux Claude Code's
   seccomp filter rejects every `AF_UNIX` socket, so the container gateway
   and ssh-agent signing need a per-machine `allowAllUnixSockets: true`,
   which is only safe paired with absolute `denyRead` entries for the host's
   daemon and IPC sockets (Docker / Podman, `/run/user/<uid>` with the user
   D-Bus and systemd manager, the system bus, X11, WSL interop).
   `docs/setup/secure-agent-setup.md` lists them; verify check 12e
   (whenever the flag is set) and a `sandbox-lint` invariant require that
   cover, the whole `/run/user/<uid>` of the current uid included (#1809),
   and the containerd, libvirt, LXD and Incus sockets (#2757).
   `sandbox.excludedCommands` carves out
   commands that need host auth the sandbox blocks:
   - `gh` (OS keyring and, on macOS, Security.framework TLS
     verification); the blast radius is held by layers 3 (`gh auth
     token` / `gh auth refresh` denied) and 4 (`gh` writes gated by
     `ask`).
   - the vetted-ops **read** dispatcher, which spawns `gh` and so
     inherits the same need; it alone is also `allow`ed, never
     `vetted-op` itself, because `--caller` is argv. It is excluded and
     allowed in its launcher form,
     `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read …`,
     which the read-only gatherer agents use too (#1393). The launcher
     runs uv from a cache the sandbox cannot write (#2176), and it sits
     under the fixed path `~/.claude/magpie/vetted-ops` rather than a
     versioned plugin-cache glob (#1406; see
     [`vetted-command-surface.md`](vetted-command-surface.md)).
     A direct `uv run --project` / `uvx --from` launch of a dispatcher
     reuses `~/.cache/uv`, so it is neither excluded nor allowed, and
     sandbox-lint reports such a rule.
   - the vetted-ops **tracker** dispatcher, `vetted-op-tracker`, through
     the launcher (#1448).
     The status-rollup and body-field writes need a `gh` that can verify
     TLS, and `tools/github-rollup` / `tools/github-body-field` call `gh`
     from a `uv run` subprocess, so every skill using them failed in the
     sandbox.
     It refuses every operation except the tracker procedures
     before reading the policy, and their runner refuses any `gh` call
     outside `repos/<tracker>/`.
     It is on `ask` and never `allow`, so each write keeps its
     confirmation.
   - the vetted-ops write dispatcher `vetted-op`, through the launcher (#1952):
     inside the sandbox it cannot read `~/.claude/magpie/` to start, and
     its `gh` could not verify TLS.
     Every operation is a fixed `gh` argv with no shell and bodies read
     only from the owner-only workspace, so it reaches less than the bare
     `gh *` exclusion; it too is on `ask` and never `allow`.
     Both write dispatchers refuse `--config` whenever an operation runs
     (a dry run, `policy` and `list-ops` keep it) and act only on a
     discovered policy that is byte-for-byte a copy the user placed in
     `~/.config/apache-magpie/vetted-ops/` (home from the password
     database, not `$HOME`), so an agent-written or renamed-into-place
     policy cannot widen the body workspace or re-target the writes.
     sandbox-lint's `expected.json` carries both write dispatchers in their
     launcher form in `excludedCommands` and `ask`; its tests assert each is
     excluded and asked but not allowed, and its invariants fail an
     excluded or allowed write dispatcher that no `ask` rule matches.
   - the private-tracker batch dispatchers `vetted-op-tracker-batch` and
     `vetted-op-tracker-batch-unprompted`, and the git dispatcher
     `vetted-op-git`, each through the launcher and on `ask`
     (`tools/sandbox-lint/expected.json`); sandbox-lint accepts an `allow`
     for `vetted-op-tracker-batch-unprompted` alone, which runs only a policy
     set to `private_tracker_writes = "none"` (#2369; see
     [`vetted-command-surface.md`](vetted-command-surface.md)).
   - the cloud dispatcher `vetted-op-cloud`, through the launcher and on `ask` by default (#2893).
     Cloud reads run outside the sandbox with separate credentials.
     The file tools and sandbox deny access to `~/.aws`, `~/.config/gcloud`,
     `~/.azure` and `~/.config/apache-magpie/cloud`.
   - the adversarial-review tool, in its single-line form
     (`~/.claude/magpie/adversarial-review/launcher/adversarial-review *`),
     because the reviewer CLIs need network and their own credentials
     (#1371). The path is the fixed link its plugin's `SessionStart` hook
     maintains, never a `*` where the version sits, which would also match
     `uv` options spliced in there; sandbox-lint rejects a `*` before the end
     of any excluded command. The plugin cache and the link are `Edit`-denied, and there is
     deliberately no `allow` rule, so every run keeps its prompt.
     Install Step R wires it; verify check 14 checks the exclusion, the
     deny and the absence of an allow.
   - `roborev *` (optional, third-party): the
     [roborev](../../../docs/setup/companion-skills.md#roborev) CLI reads
     its config, review database and daemon state under `~/.roborev/`.
     It is not in the reference settings. Install Step B adds it with a
     catch-all `Bash(roborev *)` ask and no `allow`, since outside the
     sandbox `review --local` runs an agent, `--repo` reaches any checkout
     and even `status --server` dials out, and `Edit`-denies
     `.roborev.toml` and `~/.roborev/**`, which pick the agent, endpoint and
     hooks the daemon runs. Optional Step B.2 moves the daemon to a fixed
     unix socket and makes `~/.roborev/` readable (never writable) from the
     sandbox so the post-commit hook reviews the agent's own commits, at the
     cost of letting any sandboxed command drive the daemon without the
     prompt. Verify check 17 covers both.
   - `~/.claude/scripts/magpie-run-evals.sh` (optional), so a suite
     can be graded by `claude -p` from inside the sandbox.

   That list is closed: sandbox-lint accepts an exclusion only when it is
   one of these entries or a narrowing of one (`EXCLUDED_COMMAND_ALLOWLIST`),
   because no check can recognise every command that runs its arguments.
   An adopter adds its own in
   `.apache-magpie-overrides/sandbox-lint/excluded-commands.txt`, and those
   still have to pass the runs-anything check.

   An exclusion runs whatever the command executes **outside** the
   sandbox, so the executed code must not be writable by the thing
   being sandboxed. The non-`gh` entries above therefore address code
   outside the repository — the plugin cache, `~/.claude/magpie/` and
   `~/.claude/scripts/`, none inside any `allowWrite` root or working
   directory (`permissions.additionalDirectories`, which the sandbox
   also makes writable) — with
   `permissions.deny` `Edit(…)` rules over the same paths. An in-repo path cannot carry
   that guarantee: without a deny the agent rewrites what runs
   unsandboxed, and a deny only stops the agent's editing tools while
   the file stays in a tree the agent can otherwise reach. The
   mechanical cost is separate and already solved — an `Edit(path)`
   deny merges into `sandbox.filesystem.denyWrite`, so an in-repo
   denied path must also join the `sandbox_write_denied` anchor in
   `.pre-commit-config.yaml` or the three whitespace hooks abort the
   run (#1309).

   A second, independent deny protects the vetted-ops **policy** — the
   file the dispatcher consults to decide which caller may run which
   operation — on both surfaces it can resolve to: the
   `magpie-vetted-ops` plugin-cache install and the committed
   `.apache-magpie-overrides/tools/vetted-ops/**` override, plus
   `//**/.apache-magpie-overrides/tools/vetted-ops/**` because the write
   dispatchers discover their policy from the directory they run in
   (a symlink on that path is refused). An agent
   able to rewrite the policy grants itself the whole write catalogue
   regardless of which dispatcher binary handles the call, and both
   write dispatchers run outside the sandbox. The override is the in-repo case
   described above, `sandbox_write_denied` entry included (#1308,
   #1309). The framework's own dispatcher source at
   `tools/vetted-ops/` is deliberately left un-denied — it is PR-gated
   code, and a write-deny there would make the whole tree read-only to
   every sandboxed subprocess, `prek`'s fixers included.

   The `gh` exemption applies only to invocations made of `cd …` /
   `gh …` parts; the same whole-command shape rule governs the other
   entries. The rule and its failure signature are in
   [`sandbox-diagnostics.md`](sandbox-diagnostics.md).

   `sandbox.filesystem.allowRead` grants Docker Desktop's CLI
   directories `~/.docker/bin/` and `~/.docker/cli-plugins/` as exact
   paths by default, so `docker`, `docker compose` and `docker buildx`
   start inside the sandbox; the rest of `~/.docker` stays denied, and
   `Read(~/.docker/**)` still denies it to the file tools (#1404; see
   [`container-gateway.md`](container-gateway.md)).

   `sandbox.network.allowedDomains` stays deliberately narrow: beyond the
   service hosts the skills call, it carries only the build-time download
   hosts prek needs — `*.crates.io` and `static.rust-lang.org` for the
   `lychee` toolchain, and `registry.npmjs.org`, `nodejs.org` and
   `releases.astral.sh` for the node and python hook environments
   (#1565). sandbox-lint's `expected.json` carries all five, and the
   update skill reports any of them missing as drift.
   Apache-specific hosts are not in those shared defaults (#1978).
   `tools/agent-isolation/claude-settings.asf.fragment.json` carries them,
   and setup adds it only for a project whose resolved `project.md` holds one
   explicit `organization: ASF` declaration:
   `setup_preflight/organization_network.py` ignores comments, fences and
   examples, treats anything else as not ASF, and refuses a fragment whose
   grants differ from the reviewed set.
   Antigravity has no project-scoped rule file, so `agent-iso agy` applies
   the same selection per session: for an explicit ASF checkout it runs the
   selector from agy's own installed Magpie plugin
   (`~/.gemini/config/plugins/magpie/`, its real path inside that directory),
   whichever wrapper copy is sourced, with a stripped environment
   and no site-packages, on the Python 3.14 that `magpie-python` finds rather
   than the often older `python3` on `PATH`, taking the launcher only when its
   real path is outside the checkout, the launch directory and the directories
   above it (home, its parents and system install locations aside), temporary
   directories and `~/.cache` (never one from the checkout or an
   agent-writable cache; the launcher itself refuses such a Python) and handing
   it only the `PATH` directories outside them, since uv runs each Python it
   meets on `PATH` while looking for one, finds the
   checkout root by the nearest `.git` without running `git`, accepts only
   the reviewed host list, fails
   closed on an unreadable user profile or a rule it cannot anchor, and passes
   the hosts as `read_url(...)` rules with `agy --settings`, together with the
   user-scope `allow` / `ask` / `deny` lists and sandbox switches, nothing
   written to Antigravity's settings. The user approves it once per checkout:
   the first launch asks on the terminal (default yes) and records the answer
   in `~/.gemini/config/magpie-agy-asf`, under the directory the shipped
   profile denies agents writing, outside every checkout; with no
   terminal and no answer there is no grant. `AGENT_ISO_ASF=1` grants without
   asking, `AGENT_ISO_ASF=0` or a user-supplied `--settings` skips it (#2003).
3. **Tool permissions** — the host's `permissions.deny` blocks denied
   paths/binaries (`Read(~/.ssh/**)`, `Bash(curl *)`, …).
   It denies edits to every Magpie plugin in Claude Code's plugin cache
   (`Edit(~/.claude/plugins/cache/apache-magpie/**)`), since plugin hooks run
   outside the sandbox too, and keeps gpg's secret keys unreadable although
   `~/.gnupg/` is readable: the local template's `denyRead` carries
   `~/.gnupg/private-keys-v1.d` and the floor a matching `Read()` deny, as
   signing goes through gpg-agent.
   sandbox-lint requires both denies, refuses an `allowRead` entry that opens
   the secret keys (an absolute home path read as its `~` spelling), and
   requires the `denyRead` entry below any `allowRead` entry above them (#2757).
   The same rule covers gpg's revocation certificates (`~/.gnupg/openpgp-revocs.d`),
   the secret keyring of gpg before 2.1 (`~/.gnupg/secring.gpg`)
   and the credential files inside `~/.config/git/`,
   `~/.local/share/uv/` and `~/.cache/`.
   The check also runs upward (#3615):
   an `allowRead` or `allowWrite` entry that is a strict ancestor of `~/` is refused (`/home` and `/Users` always, plus any ancestor of the linting host's `HOME`),
   a readable parent such as `~/.config` requires a `denyRead` entry for every forbidden credential path below it (`~/.config/gh`, `~/.config/apache-magpie`, `~/.config/gcloud`) and for `~/.config/uv/uv.toml`,
   `~/.freehand` is in both forbidden sets,
   and `permissions.additionalDirectories` is checked against all forbidden credential directories, not only the cloud ones.
   `Edit()` denies keep sandboxed commands out of the caches under `~/.cache/`
   that Corepack, gitstatus and Powerlevel10k load code from.
   The home paths every shipped harness profile keeps from the agent are one
   list, `agent_guard.protected_home` (credential directories, gpg's secret
   keys, `~/.netrc`, git's two credential files, uv's credentials store, the
   Hugging Face tokens, npm's and PyPI's saved tokens, the saved sign-ins of
   Codex, Claude Code and Goose, the PonyMail session, the host-only uv config): the Junie
   guard reads it, and a parity test holds the literal lists to it (the Claude
   Code baseline and sandbox-lint's required denies, which Pi and Goose
   inherit, Antigravity's `settings.json`, `junie-iso`'s required `denyRead`
   and the documented Junie `sandbox.json`).
   `agent-iso` puts `PATH` entries a sandboxed command can write (the launch
   directory, temporary directories, `~/.cache`, relative entries) after the
   others, so the agent's hooks and excluded commands find the system `git`
   or `python3` first (#2757).
   The commands the launcher itself runs (the agent, `git` for the
   current-repo grant, Goose's `node`, `python3`, `magpie-python`) come from
   the first `PATH` match whose directory and resolved file both lie outside
   those places; with only refused matches the launch stops with status 126
   and names the path. A launch from the home directory still runs the agent,
   `git` or `node` installed under home, with a warning.
   A run of two or more leading slashes, the working directory's included, is compared as one.
   `env` is run as `/usr/bin/env`.
4. **Forced confirmation** — `permissions.ask` on `git push` and,
   on every `gh` **write** subcommand, listed one by one (`gh pr merge`,
   `gh issue close`, `gh release delete`, `gh api`, …). Not on a
   catch-all `Bash(gh *)`: Claude Code evaluates deny, then ask, then
   allow, and a matching ask rule prompts even when a more specific
   allow rule also matches, so a catch-all would silently defeat the
   read-only allows (`gh pr view`, `gh * list`, …) and prompt on every
   read. A subcommand in neither list falls through to the mode's
   default (prompt in default mode, classifier in auto).

   `gh api` asks only in its write shapes (#1432). It sends something
   other than a GET only when it names a method (`-X` / `--method`),
   sends request fields (`-f` / `-F` / `--field` / `--raw-field`, which
   switch the default to POST) or sends a body (`--input`), so the ask
   list matches each of those flags both right after `gh api` and later
   in the command, value attached or separate. It also asks on `-i`
   (`--include`), `gh api`'s only boolean short flag: a write flag can be
   bundled behind it (`-iXPOST`, `-iFquery=@q.graphql`), and such a
   cluster matches none of the per-flag rules. A plain GET (with `--jq`,
   `-H` or `--paginate`) does not prompt, and the specific `gh api` GET
   allow rules, which a blanket `Bash(gh api *)` ask had silently
   overridden, take effect. GraphQL still asks, since every call sends
   `-f query=…` and a pattern cannot tell a query from a mutation.
   The settings template no longer allows `Bash(gh api graphql *)`, and
   sandbox-lint refuses an `allow` rule for `gh api`, `gh api *` or
   `gh api graphql *` (#2375).
   sandbox-lint's `expected.json` mirrors the rules.

   The **allow** half ships too (#1393). `setup-isolated-setup-install`
   carries the reference `permissions.allow` set into an adopter's
   settings merge alongside `deny` and `ask` — `gh` reads (with
   `gh auth status` allowed only as the bare command, so a call with
   flags prompts, #2019), both vetted-ops read forms, the archive and
   mailbox MCP tools that read one named thread, message or draft or
   report auth state, the roster MCP tools, and the registry `WebFetch`
   hosts (`cveawg.mitre.org`, `pypi.org`, `lists.apache.org`) — and
   `setup-isolated-setup-update` diffs it, because a missing read-only
   entry is a prompt on every skill run. Whole-mailbox and whole-list
   searches and draft creation (`mcp__gmail-plaintext__create_draft`)
   stay off it, so those calls reach the operator as a prompt (#2020).
   Only read-only entries belong there; `vetted-op` (writes) stays
   on `ask`.
   Install Step V now describes three entry points over one catalogue and
   adds `vetted-op-tracker` and `vetted-op` to both `ask` and
   `sandbox.excludedCommands`.
   The update skill reports either write dispatcher in `allow`, or an
   excluded one with no matching `ask` rule, as a must-fix, and a missing
   exclusion or `ask` entry as drift; the verify skill fails the check on an
   excluded write dispatcher with no `ask` rule, and on a missing `vetted-op`
   exclusion (#1448, #1956).

Pinned system tools (`bubblewrap`, `socat`, agent CLI) are aged through a
cooldown window; bumps are PRs, not silent updates. The window is the
framework's 7-day default unless a tool's `[tools.<name>]` table in
`tools/agent-isolation/pinned-versions.toml` sets its own
`cooldown_days`; `bubblewrap` carries `cooldown_days = 1`, so a pin
carrying a sandbox-setup security fix can move a day after release
(#1360; pinned at 0.13.1 since #1721).

## Out of scope

- The human-in-the-loop *confirmation* itself (that is the modes' job);
  this area provides the OS-level enforcement underneath it.
- Editing `.claude/settings.json` (it is in the `deny` list).

## Acceptance criteria

1. Filesystem and network default-deny with explicit allow-lists in the
   reference setup; Antigravity's different boundaries are documented above.
2. The clean-env wrapper strips credential-shaped vars before exec.
3. `git push` and every `gh` write subcommand are in `permissions.ask`,
   the read-only `gh` subcommands are in `allow`, and no catch-all
   `Bash(gh *)` sits in `ask`; secret/cred files are in `permissions.deny`.
4. `gh api` asks in each write shape (`-X`, `--method`, `-f`, `-F`,
   `--field`, `--raw-field`, `--input`, directly after `gh api` or later)
   and not on a plain GET; no blanket `Bash(gh api *)` sits in `ask`.
5. The adopter install merges `permissions.allow` with `deny` and `ask`,
   and the update skill diffs it.
6. The dogfooded `allowedDomains` includes `registry.npmjs.org`,
   `nodejs.org` and `releases.astral.sh`, so a sandboxed `prek run` builds
   its node and python hook environments; the update skill reports their
   absence as drift (#1565).

## Validation

```bash
uv run --project tools/agent-isolation --group dev pytest
uv run --directory tools/agent-guard --group dev pytest
uv run --project tools/permission-audit --group dev pytest
uv run --project tools/egress-gateway --group dev pytest
magpie-python -c "import json,sys; s=json.load(open('.claude/settings.json')); \
  ask=s['permissions']['ask']; \
  sys.exit(0 if any(a.startswith('Bash(git push') for a in ask) \
    and 'Bash(gh pr merge *)' in ask and 'Bash(gh *)' not in ask \
    and 'Bash(gh api -X*)' in ask and 'Bash(gh api *)' not in ask else 1)"
uv run --project tools/sandbox-lint --group dev pytest
magpie-python tools/dev/sync-hook-managers.py --check
uv run --project tools/setup-preflight --group dev pytest \
  tools/setup-preflight/tests/test_session_hook.py
```

## Known gaps

- `stable`; drift shows up when a new state-mutating command is added to a
  skill without a matching `ask` rule — the plan pass flags it.
  <!-- gap-closes-when: none (narrative) -->
- **`tools/agent-guard/` and `tools/egress-gateway/` are new additions**
  since the last pilot cycle; end-to-end integration with a real adopter
  session has not yet been exercised.
  Unverified: no evidence either way was found in the tree on the
  2026-11-29 and 2026-12-06 syncs.
  <!-- gap-closes-when: none (narrative) -->

## Antigravity setup lifecycle

The four `setup-isolated-setup-*` skills route Antigravity requests to
`docs/adapters/harnesses/antigravity.md` and stop before the Claude-specific procedure.
The install route proposes merging the user-scope profile into
`~/.gemini/antigravity-cli/settings.json` and a single guard registration into
`~/.gemini/config/hooks.json`, preserving unrelated settings and hooks and
requiring review of conflicts; it never asks for per-repository setup.
Installing the plugin (`agy plugin install https://github.com/apache/magpie`)
must not introduce a second snapshot installation.
Verification distinguishes static configuration from live enforcement;
update and doctor report drift or diagnoses without applying changes.
Generic setup reconciles installed profiles and removes their guard references
before uninstalling the source.

## Pi setup lifecycle

The four `setup-isolated-setup-*` skills route Pi requests to `docs/adapters/harnesses/pi.md`
and stop before the Claude-specific procedure.
The install route proposes the one per-user `pi install git:github.com/apache/magpie`,
which brings the skills, the guard, the rules and the bash sandbox together;
it never installs the package per project (`-l`) and writes nothing into the repository.
Verification checks that the package is user-scope and exercises the guard, rules and sandbox live;
update reports the package ref and leaves `pi update --extensions` to the user;
uninstall is `pi remove git:github.com/apache/magpie`, which removes the secure setup with the skills.

## Goose setup lifecycle

The four `setup-isolated-setup-*` skills route Goose requests to `docs/adapters/harnesses/goose.md`
and stop before the Claude-specific procedure.
The install route proposes the per-user `goose plugin install https://github.com/apache/magpie`
and the `npm ci` of the sandbox runtime into the plugin, then the `agent-iso goose` launch;
it never installs the plugin into a project's `.agents/plugins/` and writes nothing into the repository.
Verification checks the plugin, its hook and sandbox runtime, and exercises the guard, rules and sandbox live;
update reports the plugin ref and leaves `goose plugin update magpie` and the `npm ci` to the user;
uninstall removes `~/.agents/plugins/magpie/`, which removes the secure setup with the skills.

## Grok setup lifecycle

The four `setup-isolated-setup-*` skills route Grok requests to `docs/adapters/harnesses/grok.md`
and stop before the Claude-specific procedure.
The install route proposes either the `magpie-agent-guard` marketplace plugin or, for a source or snapshot install,
the single project hook from `plugins/magpie-setup/templates/grok-agent-guard-hook.json`, never both,
plus the per-user Python 3.14 and `magpie-python` launcher the guard runs through;
it never grants or resets Grok trust and writes no Claude configuration.
Verification checks with `grok inspect --json` that exactly one Magpie action-guard hook is active,
then probes one permitted command and one guard denial live, and reports static and live checks separately;
the guard inspects shell commands only and does not sandbox native file tools, MCP tools or the rest of the process.
Update reports drift and the refresh without applying them;
doctor tells guard denials apart from a hook that failed closed, Grok permission rules, an untrusted project hook,
and provider or login problems.
The hook itself is specified under **Grok action guard** in `adoption-and-setup.md`.

## Kiro and OpenCode setup lifecycle

The four `setup-isolated-setup-*` skills route Kiro CLI and OpenCode requests to `docs/adapters/harnesses/kiro.md` and `docs/adapters/harnesses/opencode.md`
and stop before the Claude-specific procedure; `setup-upgrade` applies no `[bypass]` item on either, as on any harness other than Claude Code.
For Kiro the install route proposes copying the `plugins/magpie-setup/templates/kiro-agent-guard-hook.json` template to `.kiro/hooks/magpie-agent-guard.json`, a workspace hook on the `shell` matcher that loads the guard engine staged for Kiro, or the one `MAGPIE_AGENT_GUARD_SRC` names as an override, then the `kiro-iso` clean-environment wrapper;
verify accepts either engine source, doctor names a missing or invalid staged engine, and update reports a staged engine older than the installed tag.
That hook guards V3 sessions only: install, verify and doctor say that a `--v2` run needs the agent-configuration form, and doctor tells an unguarded `--v2` run apart from a guard failure.
For OpenCode it proposes one symlink, never a copy, of the `plugin.js` guard plugin into the project or the user scope, never both, then the `opencode-iso` wrapper.
Magpie adds no OS-level sandbox for either harness, the guard inspects shell commands only, and no Claude configuration is required or written.
A harness with no paragraph in a skill's `runtime-routing.md` is not routed: the skill stops and reports that instead of falling into the Claude-specific procedure.
