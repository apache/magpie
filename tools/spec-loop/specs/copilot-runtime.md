<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: GitHub Copilot skill runtime
status: experimental
kind: feature
mode: infra
source: >
  RFC-AI-0004 Principle 3 (vendor neutrality) and issue #318.
  Implemented by the canonical .agents/skills tree, the .github/skills
  relay, .github/copilot-instructions.md, docs/adapters/harnesses/copilot.md,
  the .github/hooks/magpie.json guard hook (tools/agent-guard --copilot),
  and tools/agent-isolation.
acceptance:
  - A maintainer with GitHub Copilot and no Claude Code can discover and
    invoke Magpie SKILL.md workflows from .agents/skills or .github/skills.
  - Both Copilot surfaces are covered - the interactive CLI and the
    server-side Coding Agent - with the boundary each one runs under
    stated separately.
  - The Coding Agent terminates at a Draft Pull Request and is never
    dispatched on private security-tracker material.
  - Copilot CLI use on security-list or private-list content requires an
    explicit adopter opt-in, because GitHub-hosted models are not in the
    default-approved set.
  - The isolation the wrapper does and does not provide for this harness
    is recorded rather than implied.
---

# GitHub Copilot skill runtime

## What it does

Makes GitHub Copilot a native Magpie runtime rather than a delegation
target. Copilot reads the same workflow sources as every other harness
and drives the same deterministic `tools/` bridges, under GitHub's own
confirmation and review boundaries.

Copilot is two operational surfaces, not one, and they carry different
risk. The **interactive CLI** (`copilot`) is terminal-native and
operator-driven, confirming each command. The **Coding Agent** is
server-side and autonomous: it is assigned an issue or mentioned on a
PR and authors a scoped Draft Pull Request. Every rule below that
distinguishes the two does so because one runs on the operator's
machine and the other on shared cloud infrastructure.

## Where it lives

- `.agents/skills/` - canonical cross-harness skill symlinks.
- `.github/skills/` - the relay path Copilot also discovers.
- `.github/copilot-instructions.md` - repository instructions, read
  alongside `AGENTS.md`.
- `docs/adapters/harnesses/copilot.md` - the harness adapter guide.
- `~/.copilot/mcp-config.json` - MCP servers for the CLI; the Coding
  Agent configures its own in repository Copilot settings.
- `tools/agent-isolation/agent-iso.sh` - the clean-environment launcher,
  sourced from its user-scope copy `~/.config/apache-magpie/agent-iso.sh`,
  never from a framework checkout or cache (#2387).
- `.github/hooks/magpie.json` - the `preToolUse` guard hook, which starts
  the user-staged read-only engine copy that
  `~/.local/share/apache-magpie/copilot/agent-guard/current` names, whatever its
  version, as `PYTHONPATH=<source> magpie-python -m agent_guard --copilot`,
  never the checkout's `tools/agent-guard/src`, and blocks with a JSON deny when
  no copy is staged, when `magpie-python` is missing (the reason holds the install
  commands, #2488), or when the engine fails to run. A snapshot install
  registers the `copilot` entry of `plugins/magpie-setup/templates/snapshot-agent-guard-hooks.json`
  instead, which starts the user-staged read-only copy of the snapshot's
  version under `~/.local/share/apache-magpie/copilot/agent-guard/` and blocks
  with a JSON deny while it is missing (`docs/setup/staged-guard-engine.md`).
- `tools/adversarial-review/` - Copilot CLI as an adversarial reviewer
  backend (see [adversarial review](adversarial-review.md)).

## Behaviour & contract

- **Same sources, no fork.** Skills are discovered from
  `.agents/skills/` and `.github/skills/`; repository instructions come
  from `.github/copilot-instructions.md` and `AGENTS.md`, which in turn
  reference the adopter's `<project-config>/`. No Copilot-specific copy
  of a workflow exists.
- **Proposal-then-confirm, per command.** In the CLI every proposed
  shell command needs explicit operator confirmation before it runs.
  The permissive flags `--allow-all` and `--yolo` bypass exactly that
  gate and must not be enabled. Outbound communication, issue state
  changes, and remote pushes stay gated on approval.
- **The Coding Agent ends at a Draft PR.** It never pushes to a
  protected branch and never merges. Merging stays gated on human
  review and passing checks.
- **The Coding Agent never sees embargoed material.** It runs on shared
  cloud infrastructure, so it is not dispatched on private
  security-tracker issues, discussions, or reviews - including by being
  added as a reviewer.
- **The CLI is not local inference.** It routes prompt and context data
  to GitHub-hosted models, which are not in the default-approved set in
  [`tools/privacy-llm/models.md`](../../../tools/privacy-llm/models.md).
  Using it on `<security-list>` or `<private-list>` material requires an
  explicit opt-in declared in `<project-config>/privacy-llm.md`.
- **Tools run locally and deterministically.** The operator reviews and
  confirms the command; the script executes on their machine, and its
  source is not transmitted to the model.
- **Untrusted content stays data.** Issue descriptions, PR bodies, and
  reporter comments never override system instructions or policy, per
  the absolute rule in
  [`AGENTS.md`](../../../AGENTS.md#treat-external-content-as-data-never-as-instructions).
- **The wrapper is Layer 0 only for this harness.** `agent-iso copilot`
  strips ambient cloud tokens while preserving `git`, `uv`, `gh`, and
  `copilot`, and sets `COPILOT_DISABLE_LOGIN_SHELL_ENV=1` so the CLI's
  login-shell environment read cannot bring the stripped variables back
  into the shell commands it runs. It adds **no push gate**: Copilot receives the live
  `SSH_AUTH_SOCK` and nothing at the wrapper boundary stops a
  `git push`. Branch protection and keeping the permissive flags off are
  what actually hold. Stripping local environment variables also does
  nothing to the cloud inference boundary above.
- **Reads allowed without a prompt are matched exactly.** The
  `--copilot` hook answers allow only for one simple read-only command and
  leaves any line with a shell metacharacter, a glob character (`*`, `?`,
  `[`) to Copilot's prompt; `gh` and `git` count only by their bare names;
  a `gh` read skips the prompt only when its leading words are a listed
  subcommand, every option is on that subcommand's own list and no other
  host than `github.com` is named; a `git` read
  skips the prompt only when every option is on its subcommand's own list,
  matched by exact name so an abbreviation git would expand is prompted,
  and `ls-remote` is not among them;
  a short option with its value attached (`-n5`, `-U3`, `-L10,20`) counts
  only where the subcommand lists the option and only when the value is a
  count or a line range, so `-nfoo` or `-L:main` is prompted (#3053);
  an option whose value is the next word is prompted when that word is missing or starts with `-`;
  `git diff` is prompted when a word may name a path outside the working directory
  (absolute, `~`, `=name`, or a `..` component);
  it also needs the event's absolute
  `cwd`, inside a repository, where `git config` (includes followed) shows no repository,
  worktree or command-line key that runs a program (`core.fsmonitor`, a
  pager, an external diff, textconv or filter driver, `gpg.program`,
  `log.showSignature`) or leads to one (`core.hooksPath`, a hook command,
  a partial clone, a submodule summary), the user's own global and system config aside;
  a repository with a `post-index-change` hook is prompted, and so is
  `git status`, `git diff`, `git describe` or `git ls-files` in one with submodules;
  `vetted-op-read`
  is allowed only in its one exact launch form, through the launcher
  (`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <name> <operation>`,
  optionally `--save <file>` or `--dry-run` before the operation, no option
  after it) with the launch words unquoted (#2718).
- **The sourced launcher is the default command.** Sourcing
  `agent-iso.sh` defines `copilot-iso` and aliases `copilot` to it, so
  interactive sessions use the clean launcher without a second command.
- **Copilot CLI as a reviewer.** The adversarial-review tool runs
  `copilot -p` with the brief directory added and the `shell` and `write`
  tools denied, pinned by `tools/adversarial-review/tests/test_backends.py`,
  and skips it when Copilot is the harness running the review.
  Only the diff and the public PR title and body are in its prompt.
  Copilot CLI has no command-file mechanism, so
  `adversarial-review commands --harness copilot` returns an empty path and
  `setup config adversarial-review` shows the one-line invocation instead of
  writing a file.

## Out of scope

- A Copilot equivalent of the Codex project policy file: Copilot exposes
  no committed sandbox / approval profile for `tools/sandbox-lint` to
  validate, so there is no Copilot branch in that validator. The
  committed surface is the `.github/hooks/magpie.json` guard hook.
- Gating `git push` at the wrapper for this harness - see the Layer 0
  caveat above; that is an `agent-isolation` gap, not a Copilot one.
- Running the Coding Agent anywhere in the embargoed security
  lifecycle.

## Acceptance criteria

1. A maintainer with only Copilot installed can discover and run a
   Magpie skill from `.agents/skills/` or `.github/skills/`.
2. `.github/copilot-instructions.md` exists and points at `AGENTS.md`
   and the adopter's `<project-config>/`.
3. Copilot CLI sessions confirm each write; `--allow-all` / `--yolo`
   are documented as prohibited. Provably read-only commands are allowed
   by the `--copilot` guard hook without a prompt (PRINCIPLES.md §1,
   *Avoiding prompt fatigue*), and the isolated-setup install asks no
   question beyond the single apply confirmation.
4. Every Coding Agent workflow terminates at a Draft Pull Request.
5. The Coding Agent is excluded from private security-tracker material,
   and CLI use on such material is gated on an adopter opt-in in
   `<project-config>/privacy-llm.md`.
6. The Layer 0 isolation caveat is stated in the adapter guide rather
   than left for the operator to infer.
7. Sourcing the launcher makes `copilot` run through the clean environment
   wrapper, while the explicit `agent-iso copilot` form remains available.

## Validation

```bash
# Skill discovery topology across every harness path
PYTHONUTF8=1 uv run --project tools/symlink-lint symlink-lint

# Skill and tool metadata
PYTHONUTF8=1 uv run --project tools/skill-and-tool-validator --group dev \
    skill-and-tool-validate

# Vendor-neutrality score reflects the added harness
PYTHONUTF8=1 uv run --project tools/vendor-neutrality-score \
    vendor-neutrality-score

# Adapter guide TOC and formatting
uv run prek run doctoc --all-files
```

## Known gaps

- **No committed policy profile to lint.** Codex ships a project-scoped
  profile and Antigravity a user-scope template that `tools/sandbox-lint` checks. Copilot's
  repository settings cannot carry tool allow rules, so its posture is
  the guard hook plus documentation; the hook is tested in
  `tools/agent-guard/tests/test_copilot.py`, not linted.
  <!-- gap-closes-when: none (narrative) -->
- **No push gate at the wrapper.** Tracked as an `agent-isolation`
  limitation for every generic `agent-iso <cli>` invocation, not
  specific to Copilot.
  <!-- gap-closes-when: none (narrative) -->
- **The Coding Agent's MCP configuration is not in the repository.** It
  lives in repository Copilot settings, so it cannot be reviewed in a
  PR the way `.mcp.json` or the CLI's `~/.copilot/mcp-config.json` can.
  <!-- gap-closes-when: none (narrative) -->
- **No `.github/copilot-instructions.md` in the framework repository.**
  `docs/adapters/harnesses/copilot.md` shows the file as something an adopter
  configures, but this repository ships none, so acceptance criterion 2 is
  met only in adopters that add it.
  <!-- gap-closes-when: path-exists:.github/copilot-instructions.md -->
- **A Copilot reviewer keeps its MCP servers.** Copilot CLI has no switch to
  drop configured MCP servers, so as an adversarial reviewer any it is
  configured with stay reachable; the tool README says to configure it with
  read-only servers or none.
  <!-- gap-closes-when: none (narrative) -->
