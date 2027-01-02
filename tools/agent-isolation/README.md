<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [`tools/agent-isolation/` — secure agent setup helpers](#toolsagent-isolation--secure-agent-setup-helpers)
  - [Prerequisites](#prerequisites)
  - [Files](#files)
  - [Usage at a glance](#usage-at-a-glance)
  - [Explicit environment opt-in](#explicit-environment-opt-in)
  - [Referenced by](#referenced-by)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# `tools/agent-isolation/` — secure agent setup helpers

**Capability:** substrate:sandbox

**Harness:** agnostic

[`sandbox-status-line.sh`](sandbox-status-line.sh) is Claude Code only.
The generic launcher has a dedicated Junie branch that validates its global network policy and forces CLI sandbox mode.

This directory ships the moving pieces the framework's
[`docs/setup/secure-agent-setup.md`](../../docs/setup/secure-agent-setup.md) document
references. It is not a Python project (unlike the sibling tools
under `tools/cve-tool-vulnogram/` and `tools/gmail/oauth-draft/`) — these are
plain shell scripts plus a TOML manifest of pinned upstream
versions.

The clean-environment launcher [`agent-iso.sh`](agent-iso.sh) provides
harness-agnostic env isolation. When sourced, it exposes twelve named
aliases, all sharing the same `env -i` credential-strip core:

- **`claude-iso`** — launches Claude Code; additionally injects a one-shot
  `--settings` sandbox `allowRead` grant for the current repo (Claude-specific).
- **`opencode-iso`** — launches OpenCode with the same clean env; no settings
  grant and no OS-level filesystem isolation from Magpie (that requires a
  sandbox the adopter runs around the whole agent).
- **`grok-iso`** — launches Grok Build with the same clean env, requiring
  `~/.grok/sandbox.toml` to define a `magpie` profile that denies credential
  reads and `.env` files, restricts child-process network, and keeps `~/.cache`
  writable for the guard hook; it then forces `--sandbox magpie` on macOS and
  Linux. It is the same as `agent-iso grok`.
  See the [Grok adapter](../../docs/adapters/harnesses/grok.md#isolation).
- **`kiro-iso`** — launches Kiro CLI (the `kiro` name normalises to its
  `kiro-cli` binary, and sourcing aliases `kiro-cli`, not Kiro's IDE launcher `kiro`)
  with the same clean env plus `MAGPIE_AGENT_GUARD_SRC` when set, which overrides the Kiro guard
  hook's staged engine; like OpenCode, it gets no `--settings` grant and no OS-level filesystem
  isolation from Magpie.
- **`junie-iso`** — launches Junie with the same clean env, requiring
  `~/.junie/sandbox.json` to deny credential reads, protect user/project config
  and guard-code writes, and restrict network domains; it then forces
  `--sandbox` on macOS and Linux. It is the same as `agent-iso junie`.
  See the [Junie adapter](../../docs/adapters/harnesses/junie.md#isolation).
- **`codex-iso`** — launches OpenAI Codex CLI; `codex` is aliased to it.
- **`cursor-agent-iso`** — launches Cursor Agent CLI; `cursor-agent` is
  aliased to it.
- **`agy-iso`** — launches Antigravity; `agy` is aliased to it.
- **`pi-iso`** — launches Pi (its own extension runs bash inside
  `sandbox-runtime`; see the [Pi adapter](../../docs/adapters/harnesses/pi.md));
  `pi` is aliased to it.
- **`goose-iso`** — launches Goose through its sandbox runtime; `goose` is
  aliased to it.
- **`aider-iso`** — launches Aider; `aider` is aliased to it.
- **`copilot-iso`** — launches GitHub Copilot CLI; `copilot` is aliased to it.
- **`agent-iso <cli>`** — launches *any* agentic CLI (`codex`, `cursor-agent`,
  `agy`, `grok`, `aider`, …) with the same credential strip. The `--settings`
  injection is skipped for non-Claude CLIs, which get no filesystem isolation
  from Magpie unless the adopter runs a sandbox around the whole agent. Junie,
  Grok and Goose are the wrapper exceptions: Junie and Grok validate their
  restricted global policies and force their CLI sandboxes, and Goose runs
  inside the sandbox runtime (Pi gets `sandbox-runtime` for bash from its own
  extension).
  The `-w` / `--worktree` flag is a
  Claude-only control flag and is stripped from the argv of non-Claude CLIs
  (it has no meaning for them). For `agy` inside an explicit ASF project, it
  passes the reviewed ASF hosts as session-only `read_url` rules with
  `agy --settings`, once the user has approved that checkout (asked on the
  first launch, default yes)
  ([ASF hosts for ASF projects](../../docs/adapters/harnesses/antigravity.md#asf-hosts-for-asf-projects)).
  The Layer 0 env passthrough (including
  `SSH_AUTH_SOCK`) is identical for every harness per
  [RFC-AI-0002 § Layer 0](https://magpie.apache.org/docs/rfcs/rfc-ai-0002/#layer-0--clean-env-wrapper);
  gating git push is a separate Layer 3 concern wired per-harness (see
  [`docs/adapters/add-a-harness.md`](../../docs/adapters/add-a-harness.md)).

All entry points enforce layer 0 of the secure-agent posture regardless of
which harness drives the session. Harness-specific layers (the in-process
action guard, the `permissions.ask` confirmation list) are wired separately
per runtime — see [`docs/adapters/add-a-harness.md`](../../docs/adapters/add-a-harness.md).

> ⚠️ **Other generic harnesses (`agent-iso <cli>`) get Layer 0 only — no push gate.**
> Claude and OpenCode ship a Layer 3 push gate (agent-guard / `permissions.ask`),
> so a `git push` from those harnesses is gated. An arbitrary CLI launched via
> `agent-iso` (`codex`, `aider`, …) receives the live `SSH_AUTH_SOCK` with
> **nothing gating `git push`**. The credential-strip posture is identical across
> harnesses, but the *net* protection is weaker: a runtime with no Layer 3 adapter
> is responsible for providing its own push gate before it is trusted with the
> agent socket.
>
> Junie has a separate Early Access guard and CLI sandbox, but these do not
> contain MCP servers or hooks and do not establish native-read denial.
> Junie has no Magpie confirmation gate for `git push`; keep Brave mode at `Off`
> and do not allowlist write commands if the session can reach an SSH agent.

## Prerequisites

- **Runtime:** Bash + coreutils — this directory is plain shell scripts plus a TOML manifest, not a Python project (the `pyproject.toml` ships only the test harness, which runs under Python 3.11+ via `uv`). The Junie launcher requires `python3` to validate `~/.junie/sandbox.json`; `claude-term-bg.sh` uses Python for one heuristic and falls back to calm when absent.
- **CLIs:** `jq` (required by `check-tool-updates.sh` and the status-line scripts), `curl` (the update check), `git` (status line / git hooks), and `gh` (optional — status-line PR title). The secure setup itself installs the pinned `bubblewrap` and `socat` (via `apt-get`) and `@anthropic-ai/claude-code@latest` (via `npm` — the agent harness is intentionally unpinned; see [`pinned-versions.toml`](pinned-versions.toml)).
- **Optional:** Node.js 22.18+ to run the Pi extension's and Goose hook's tests (`pi/policy.test.ts`, `goose/goose.test.ts`); without it `tests/test_pi_policy.py` skips. Goose users need it anyway: the hook and the launcher are TypeScript run by Node. The extension itself runs inside Pi, which installs its `@anthropic-ai/sandbox-runtime` dependency.
- **Credentials / auth:** None for these helpers; the wrapped runtime authenticates separately. For authentication requiring environment variables, use the explicit opt-in below.
- **Network:** `api.github.com` and `www.dest-unreach.org` (the release checks in `check-tool-updates.sh`); the install step also reaches the apt and npm registries.

## Files

| File | Purpose |
|---|---|
| [`pinned-versions.toml`](pinned-versions.toml) | Machine-readable manifest of pinned upstream versions for the sandbox primitives `bubblewrap` and `socat`. Each entry carries a `released` date that satisfies the framework's 7-day cooldown convention. `claude-code` is deliberately **not** pinned — the agent harness installs at `@latest` so it always carries the newest permission-rule / sandbox / prompt-injection fixes. |
| [`pi/`](pi/) | Magpie's secure setup for **Pi**, as one user-scope extension loaded by the repository's root `package.json` (`pi install git:github.com/apache/magpie`). [`magpie.ts`](pi/magpie.ts) sends every bash call to agent-guard (`--pi`, through `magpie-python`, as [`guard.ts`](pi/guard.ts) does for Goose too; a missing launcher blocks), applies the permission rules, refuses native reads and writes of credential paths and agent configuration, and runs bash in [`@anthropic-ai/sandbox-runtime`](https://github.com/anthropics/sandbox-runtime) (bash is refused if the sandbox cannot start). [`policy.ts`](pi/policy.ts) derives those decisions from the Claude Code baseline in [`tools/sandbox-lint/expected.json`](../sandbox-lint/expected.json) and reads no project configuration; [`policy.test.ts`](pi/policy.test.ts) and [`guard.test.ts`](pi/guard.test.ts) run under `node --test`, wrapped by `tests/test_pi_policy.py`. See [`docs/adapters/harnesses/pi.md`](../../docs/adapters/harnesses/pi.md). |
| [`goose/`](goose/) | Magpie's secure setup for **Goose**, shipped in the Magpie Goose plugin (`goose plugin install https://github.com/apache/magpie`; the root [`.goose-plugin/plugin.json`](../../.goose-plugin/plugin.json) names the skill directories and [`hooks/hooks.json`](../../hooks/hooks.json) registers the hook). [`hook.ts`](goose/hook.ts) is the PreToolUse hook: it sends shell commands to agent-guard (`--goose`), applies the baseline's deny rules through [`pi/policy.ts`](pi/policy.ts), refuses file tools on credential paths and Goose's own configuration, and outside approve mode blocks what would need confirmation. [`launch.ts`](goose/launch.ts) runs the whole Goose process in [`@anthropic-ai/sandbox-runtime`](https://github.com/anthropics/sandbox-runtime) with `GOOSE_MODE=approve`, using the settings [`settings.ts`](goose/settings.ts) derives from the baseline plus Goose's state directories and the model provider's host; `agent-iso goose` calls it from the installed plugin and refuses to start Goose without it. [`goose.test.ts`](goose/goose.test.ts) runs under `node --test`, wrapped by `tests/test_pi_policy.py`. See [`docs/adapters/harnesses/goose.md`](../../docs/adapters/harnesses/goose.md). |
| [`check-tool-updates.sh`](check-tool-updates.sh) | Reads the manifest and reports upstream releases that are newer than the pin AND have themselves aged past the 7-day cooldown. Side-effect-free — no installs, no edits, no PRs. |
| [`agent-iso.sh`](agent-iso.sh) | Clean-environment launcher that strips credential-shaped environment variables. The agent, `git` and Goose's `node` are resolved like its other commands, never from a directory the session can write (the launch directory and those above it, temporary directories, `~/.cache`): such a match on `PATH` is passed over for the next one, and with none left the launch stops with the path it refused. Junie additionally requires an explicit restricted global network policy and is launched with `--sandbox`; see the [Junie adapter](../../docs/adapters/harnesses/junie.md). |
| [`sandbox-bypass-warn.sh`](sandbox-bypass-warn.sh) | Claude Code `PreToolUse` hook (Bash matcher). Prints a bold-red banner to stderr whenever the model invokes the Bash tool with `dangerouslyDisableSandbox: true`. Belt-and-braces visibility for the sandbox-bypass permission prompt. Recommended user-scope (`~/.claude/settings.json`) so it fires across every session on the host. |
| [`sandbox-error-hint.sh`](sandbox-error-hint.sh) | Claude Code `PostToolUse` hook (Bash matcher). Scans the tool's stdout + stderr for the four known sandbox-shaped error signatures (SSH agent / Yubikey unreachable, loopback port-bind blocked, docker / podman socket denied, temp files blocked under `/tmp`) and prints a `[sandbox-hint]` line pointing at the matching entry in [`docs/setup/sandbox-troubleshooting.md`](../../docs/setup/sandbox-troubleshooting.md). Fail-open: any unexpected JSON shape exits silent. Recommended user-scope so the hint fires across every session. Complements `setup-isolated-setup-doctor` (the structured probe) by surfacing the catalog reference at the moment of failure, without the user having to remember the catalog exists. |
| [`sandbox-status-line.sh`](sandbox-status-line.sh) | Claude Code `statusLine` helper, and the only one Magpie ships. **Claude Code only** — the one script in this directory that is not harness-agnostic: it is wired through Claude Code's `statusLine` setting, is fed Claude Code's statusLine payload on stdin, and reads Claude Code's `sandbox.enabled` schema. No other harness the framework supports has a status-line hook of that shape; Codex, Antigravity, OpenCode and Kiro carry their sandbox posture in their own config and surface it, where they surface it at all, through their own UI. A harness that grows one gets its own helper — see [`docs/adapters/add-a-harness.md`](../../docs/adapters/add-a-harness.md). Leads with the sandbox state — green `[sandbox]`, yellow `[sandbox-auto]` when `autoAllowBashIfSandboxed` widens the blast radius, bold-red `[NO SANDBOX]` — read from `sandbox.enabled` in the active settings, project `settings.local.json` first, then project `settings.json`, then user-scope, mirroring Claude Code's own precedence, so in-session `/sandbox` toggles are reflected. Inside a linked git worktree the walk **leads with the main checkout** — that is where Claude Code scopes the project and where `/sandbox` persists the toggle, so it is the only file that can describe the session; reading `<cwd>` alone there falls through to user scope and paints a green `[sandbox]` on a session that has none. Layout-agnostic: worktrunk's `<repo>.<branch>/` siblings, `.claude/worktrees/<name>`, and plain `git worktree add` all resolve the same way, and a bare repo's worktrees — which have no main checkout at all — fall through to user scope rather than reading the bare directory's parent. Then the context that tells sessions apart: hash-coloured folder (stable per repo and worktree), git branch + dirty (`*`, changes inside submodules are not counted, or `?` when the dirty check was skipped because the repository's config sets a command, or failed) + ahead/behind (local only, no network), the branch's PR number and title (cached, gated by `gh`, silent without it), and the model. Every segment degrades to silence when its input is missing. Programs come from the system and package-manager directories and the launcher from `~/.local/bin/magpie-python`, never from the session's `PATH`; one that is not there drops only its own segment. Install user-scope. |
| [`gpg-touch-overlay.sh`](gpg-touch-overlay.sh) | Claude Code `PreToolUse`/`PostToolUse` hook (Bash matcher). Puts a window on screen while a hardware signing key blocks waiting for a touch — the case pinentry never prompts for, and which is indistinguishable from a hung `git commit`. `arm` starts a watcher before a git command that could reach the key — one that signs, or one that talks to a remote over ssh; the watcher shows the window only once the key has actually blocked, stays quiet while pinentry owns the screen, and `disarm` tears the whole process group down afterwards. Watches both signing commands — `gpg`, and the `ssh-keygen -Y sign` git runs under `gpg.format=ssh` — and, for the authentication touch a `git pull` / `push` / `fetch` over ssh asks for, the connection ssh holds open to the agent's socket while its request is out. Neither `arm` nor `wrap` starts a watcher when the card slot the operation uses has no touch policy (`gpg --card-status --with-colons`, an `on` cached for ten minutes, an `off` never): an OpenPGP signature waits on the signature slot, the ssh transport and a `gpg.format=ssh` signature on the authentication slot, a FIDO2 (`sk-`) signing key always asks, and a commit in a repository that does not sign (`commit.gpgsign`, `tag.gpgsign`, `-S`) asks nothing; an unknown policy or signing setup keeps it. `wrap` is the same watcher for git commands the agent never runs — a commit or push from the operator's own terminal: git is pointed at the script as its signing program (`gpg.ssh.program` via the argument-free `gpg-touch-wrap-ssh-keygen` symlink, or `gpg.program`) and its ssh command (`core.sshCommand … wrap ssh`), and the script runs the real program with a watcher alive for exactly that long. The window says what the touch is for — which commit or tag is being signed, what is being pushed where — and the directory, never the command itself: the command and directory are recorded per signing context under `context/` beside the registration (a password in a URL masked before it is written), the signing wrapper adds the object git hands the signer, and [`gpg-touch-overlay-describe.py`](gpg-touch-overlay-describe.py) words them, re-read each time the window is raised. Each command of an agent session has its own watcher, keyed by the session and tool-call ids in the hook payload, so a command that ends leaves its parallel siblings watched; one sent to the background, whose call ends at launch, stays watched for two minutes. Only a process `ps` shows to be the script's own watcher is signalled; any other watcher leaves by itself once its registration is gone. Its state folder is writable from the sandbox, so what is in it is not trusted and nothing outside it is ever changed through it; its own commands come from the system and package-manager directories, never from the session's `PATH`. The window's `python3` is never taken from a directory the session can write. See [`docs/setup/secure-agent-setup.md` → *Hardware-key touch overlay*](../../docs/setup/secure-agent-setup.md#hardware-key-touch-overlay) and [→ *From your own terminal*](../../docs/setup/secure-agent-setup.md#from-your-own-terminal--gits-program-config). |
| [`gpg-touch-overlay-describe.py`](gpg-touch-overlay-describe.py) | What the touch overlay says a touch is for, in one sentence: `Sign commit "…" on main in magpie`, `Push fix/x to origin (github.com:owner/repo)`, `Push rebase/v2 to pull request #3062 (…)`. Built from the blocked command (git, the vetted git operations, `gh`, ssh), the directory it runs in and, when the signing wrapper saw it, the commit or tag git handed the signer. Imported by both windows; never prints the command or a URL credential. |
| [`gpg-touch-overlay-window.py`](gpg-touch-overlay-window.py) | The window itself on Linux: a GTK overlay, one per monitor, that dims the desktop around a pulsing contact ring, over what the touch is for and its directory. Spawned by the watcher, killed by it when the touch lands. Falls back to a `zenity` dialog on a host without PyGObject. |
| [`gpg-touch-overlay-window-macos.py`](gpg-touch-overlay-window-macos.py) | The same window on macOS, drawn with Tk — a Mac has neither PyGObject nor zenity, so without this the hook has nothing to show. Main display only, and borderless rather than natively fullscreen so macOS does not switch Spaces out from under the terminal. Takes the keyboard while it is up, so a touch that lands before the key asks for one — which fires the key's OTP slot — types into the overlay instead of whatever was in front. |
| [`container-gateway-hook.sh`](container-gateway-hook.sh) | Claude Code `SessionStart` / `SessionEnd` / `PreToolUse` hook. `start` launches the per-project [container gateway](../container-gateway/) as a detached daemon so sandboxed `podman` / `docker` commands have a policy-checked socket to talk to; `stop` ends it with the session; `ensure`, wired on `Bash`, starts it again before a `docker` / `podman` command when it exited mid-session (idle timeout, another session on the project ending, a crash), with the same checks as `start`. Runs only the operator's installed copy of the gateway (`~/.claude/scripts/container-gateway/src`, or a development override outside every sandbox-writable directory) and is a silent no-op without one; in-repo copies, an `.apache-magpie/` snapshot included, are never trusted. Every action judges the session's project from `CLAUDE_PROJECT_DIR`, never the directory the agent has `cd`'d into. See [`docs/setup/secure-agent-setup.md` → *Container gateway*](../../docs/setup/secure-agent-setup.md#container-gateway). |
| [`claude-term-bg.sh`](claude-term-bg.sh) | **Opt-in quality-of-life helper (not a security control).** Keeps a calm baseline background and tints it only when Claude genuinely wants you to act (never while working, and never when it merely *finished* a turn), so a window you've tabbed away from can't sit blocked unnoticed. Distinguishes "blocked on a decision" from "finished and idle" — which look identical at the `Stop` event — via three signals across six hooks: `Stop` → `stop` (heuristic — tints only if the final assistant message reads as a question/request; a completion stays calm; needs `python3`/`python`, else defaults calm); `PreToolUse` (matcher `AskUserQuestion`) → `wait` (exact — a structured question was posed); `PostToolUse` (matcher `*`) → `reset` (calm while working, and clears the tint the instant you approve a permission prompt or answer a question); `Notification` → `notify` (tints for permission prompts only — the plain idle ping is a no-op so it can't wipe a pending question's tint); and `UserPromptSubmit` + `SessionStart` → `reset` (you replied / fresh session clears any stale tint). Writes the OSC escape to the Claude pty discovered by walking the process tree (hooks have no controlling tty); the only deterministic reset is an explicit `CLAUDE_RESET_BG` colour via OSC 11 (iTerm2 ignores OSC 111). Colours overridable via `CLAUDE_WAIT_BG` / `CLAUDE_RESET_BG`. Tested on iTerm2 + macOS; fail-soft elsewhere. See [`docs/setup/secure-agent-setup.md` → *Waiting-for-input terminal tint*](../../docs/setup/secure-agent-setup.md#waiting-for-input-terminal-tint). |
| [`sandbox-add-project-root.sh`](sandbox-add-project-root.sh) | Adds the current adopter repo's project root (and, with `--all-worktrees`, every linked git worktree's working dir) as an explicit absolute path to `sandbox.filesystem.allowRead` and `allowWrite` in the project-local, gitignored `<repo>/.claude/settings.local.json` — one entry per worktree, each in that worktree's own settings file. Defensive against [issue #197](https://github.com/apache/magpie/issues/197) — `allowRead: ["."]` does not in practice cover CWD because the harness pre-resolves the `.` literal away from the read side. The same harness behaviour drops the committed home-directory entries, so it also adds the dev-tool paths `prek` and `uv` need (`~/.gitconfig`, `~/.config/git`, `~/.cache`, `~/.local/share/uv`, `~/.local/bin`; the cache and uv dirs writable) as absolute paths — never the credential paths; `--no-tool-paths` skips them. See [`prek` or `uv` not found inside the sandbox](../../docs/setup/sandbox-troubleshooting.md#prek-or-uv-not-found-or-cannot-write-its-cache-inside-the-sandbox). Never modifies user-scope or committed project-scope. Idempotent, atomic, tolerant of missing prereqs. Invoked from `setup-isolated-setup-install`, `/magpie-setup:setup` (adopt / upgrade / worktree-init), and the `post-checkout` git hook installed by `/magpie-setup:setup adopt`. |
| [`git-global-post-checkout.sh`](git-global-post-checkout.sh) | Universal `post-checkout` git hook installed at `~/.claude/git-hooks/post-checkout` when the operator picks the **simple whole-user** flavour in `setup-isolated-setup-install`. Activated by `git config --global core.hooksPath ~/.claude/git-hooks/` so every `git checkout` / `git clone` / `git worktree add` across the host invokes it. Best-effort + idempotent + `\|\| true`: invokes `sandbox-add-project-root.sh` for any worktree with a `.claude/` directory. Trade-off documented in [`docs/setup/secure-agent-setup.md` → *Per-project vs whole-user scope*](../../docs/setup/secure-agent-setup.md#per-project-vs-whole-user-scope): `core.hooksPath` shadows per-repo `.git/hooks/*` across every repo on the host. The **dispatcher** flavour (below) supersedes this file. |
| [`git-hook-dispatcher.sh`](git-hook-dispatcher.sh) | Universal, basename-keyed git-hook **dispatcher** for the **whole-user dispatcher** flavour. Symlinked to every hook name under `~/.claude/git-hooks/`. For each git operation it runs the framework's own logic for that hook type (the `post-checkout` sandbox-allowlist sync) **and then chains through to the repo-local `.git/hooks/<name>`**, or to that worktree's `.husky/_/<name>` wrapper when session start saved the exact husky v9 path (resolved via `git rev-parse --git-common-dir`, worktree-safe; `exec`-ed with original argv + inherited stdin so a failing local hook still aborts the git op, except `post-checkout`, whose failure the dispatcher ignores as for other local hooks). Restores per-repo hooks (prek / overcommit / pre-commit / lefthook / husky / hand-written) under global `core.hooksPath`; a repo with no local hook is a clean no-op. Outside the sandbox it also gives every hook manager in the [hook-manager registry](../hook-manager/registry.json) its host-only home (the contract's home rule), and before chaining into an overcommit hook it exports the same `core.hooksPath` override the shim used so overcommit's run-time self-check accepts the hook. See [`docs/setup/secure-agent-setup.md` → *Whole-user with the per-repo dispatcher*](../../docs/setup/secure-agent-setup.md#whole-user-with-the-per-repo-dispatcher). |
| [`verified-copy.sh`](verified-copy.sh) | Installs a file or package directory from a framework checkout into the user scope, only when the checkout's copy is exactly upstream `main`: it refuses when a file under the path is modified, staged, untracked or ignored, when the path differs from `main` freshly fetched from `https://github.com/apache/magpie.git` (`--upstream` / `--branch` override), or when the checkout is the marketplace install's writable copy under `~/.cache/apache-magpie/framework/`. A file is installed with mode `0755` (`--mode` overrides), a directory's tracked files with `0644`; `--check` verifies only and prints each file's SHA-256. It reads nothing from the checkout's own repository (no configuration, hooks or index, which the agent can change): upstream is fetched into a new, empty repository, the checkout's files are compared with it by content, and the copy is written from the fetched blobs. The `magpie-security-tools` plugin ships it, and an agent runs only that copy (`~/.claude/magpie/security-tools/agent-isolation/verified-copy.sh`), never this one: the checkout's copy is code the agent can edit, so it cannot vouch for the checkout. With no plugin link the setup skills hand the copy to the user; see [where a copy is installed from](../../plugins/magpie-setup/skills/isolated-setup-update/script-inventory.md#where-a-copy-is-installed-from). |
| [`hook-manager-shim.sh`](hook-manager-shim.sh) | Transparent front for a git-hook manager, installed as `~/.claude/bin/<tool>` (with `~/.claude/bin` prepended to PATH) for the whole-user dispatcher flavour, one install per adapter in the [hook-manager registry](../hook-manager/registry.json) whose strategy uses the shim (neither `none` nor `session-start`; `prek`, `overcommit`, `lefthook` and `captainhook` today). The tool is the name it is installed under. Rewrites **only** the adapter's install action so the hook lands in the repo-local `.git/hooks/` where the dispatcher chains, instead of the shared `core.hooksPath` dir — for prek, injecting `--git-dir "$(git rev-parse --git-common-dir)"` unless the caller already passed `--git-dir`, asked for `--help`, or is outside a git work tree; for overcommit, finding `--install` or its `-i` alias anywhere in argv and setting `core.hooksPath` to `<absolute common dir>/hooks` in the next free `GIT_CONFIG_*` slot; for CaptainHook, the same override, with `install` recognised at any non-option argument that prefixes it (`captainhook -n install`, `captainhook inst`); for lefthook, running the install with `GIT_CONFIG_GLOBAL=/dev/null` while the global config holds a `core.hooksPath`, so lefthook's own `core.hooksPath` refusal does not fire and a host without one keeps its global settings. When `PATH` holds no real binary, an adapter with `install.vendor_bin` runs `<repository root>/vendor/bin/<tool>`, refusing a symlink back to the shim; a CaptainHook install also warns when one of its Composer plugins is enabled. Every other invocation passes through unchanged; no-op on hosts with no global `core.hooksPath`. Implements the install-target rule of the [hook-manager contract](../hook-manager/README.md). |

## Usage at a glance

```bash
# Initial install (read pinned-versions.toml for the bubblewrap/socat pins):
sudo apt-get install --no-install-recommends bubblewrap=0.11.1-* socat=1.8.1.1-*
# claude-code is unpinned — always install the latest for the newest security fixes:
npm install -g --no-save @anthropic-ai/claude-code@latest

# Copy the wrapper to your own config directory, from the root of a framework checkout, and source that copy:
mkdir -p ~/.config/apache-magpie
tools/agent-isolation/verified-copy.sh . tools/agent-isolation/agent-iso.sh ~/.config/apache-magpie/agent-iso.sh
source ~/.config/apache-magpie/agent-iso.sh

# Optional: make claude-iso the default `claude` (see docs/setup/secure-agent-setup.md
# for the trade-off — the alias also strips env in non-tracker sessions):
alias claude='claude-iso'

# Launch a session with no inherited credentials:
cd ~/code/<tracker>
claude-iso

# For any other harness — same credential strip, no Claude-specific settings:
agent-iso codex [codex-args]
agent-iso cursor-agent [cursor-agent-args]
agent-iso agy [agy-args]
agent-iso grok [grok-args]
agent-iso pi [pi-args]
# Grok: requires the [profiles.magpie] profile in ~/.grok/sandbox.toml and
# forces --sandbox magpie:
grok-iso [grok-args]
agent-iso grok [grok-args]
# Junie: requires a restricted ~/.junie/sandbox.json and forces --sandbox:
junie-iso [junie-args]
agent-iso junie [junie-args]
# Goose: the same strip, then the whole process in the sandbox runtime, in
# approve mode, through the installed Magpie Goose plugin's launcher:
agent-iso goose session
# Or directly without sourcing:
bash ~/.config/apache-magpie/agent-iso.sh agent-iso codex [codex-args]

# Periodically (or via /schedule weekly), check for upgrade candidates:
bash /path/to/magpie/tools/agent-isolation/check-tool-updates.sh
```

## Explicit environment opt-in

`AGENT_ISO_ALLOW` names the additional variables the launcher may pass through, separated by spaces.
Values must already be set in the invoking shell or on the invocation line; naming a variable does not obtain a credential.
For example, with `GH_TOKEN` already set for a workflow that needs GitHub authentication:

```bash
AGENT_ISO_ALLOW=GH_TOKEN agent-iso <your-runtime-cli>
```

The same mechanism supports non-secret configuration such as a project ID or region.
Consult your runtime's adapter for required variables; the [Antigravity authentication notes](../../docs/adapters/harnesses/antigravity.md#authentication-with-the-clean-environment-wrapper) show one mapping.
Credentials intentionally passed through are available to the runtime; this is an explicit exception to environment stripping, not a separate secret store.
Store persistent credentials under the runtime's home-directory convention, never in a project `.env` file.

`CLAUDE_ISO_ALLOW` remains supported for existing installations and all harnesses.
When `AGENT_ISO_ALLOW` is set, it replaces that legacy list; an explicitly empty value permits no additional variables.
Setting `KEY=value` alone does not bypass the strip.
The wrapper does not print values, and rejects invalid variable names before launching the runtime.

## Referenced by

- [`../../docs/setup/secure-agent-setup.md`](../../docs/setup/secure-agent-setup.md) —
  the user-facing setup document. Read that first.
- [`../../.claude/settings.json`](../../.claude/settings.json) and
  [`claude-settings.local.template.json`](claude-settings.local.template.json) — the
  framework's own dogfooded secure config: the committed floor, and the local
  template each contributor reconciles into `.claude/settings.local.json`. Adopters scaffold their
  own version from the example block in `docs/setup/secure-agent-setup.md`.
