<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step V — the vetted-ops split and exclusion

Read this when the walk-through reaches Step V and both of its conditions in `SKILL.md` hold:
the adopter routes forge operations or cloud reads through `vetted-ops`, and the sandbox is on.

The dispatchers have different permissions. Keep each rule scoped to its entry point.

| Entry point | Can write? | Permission |
|---|---|---|
| `vetted-op-read` | never — refused before policy or `--caller` is consulted | `allow` |
| `vetted-op-tracker` | only the tracker rollup / body-field procedures — everything else refused before policy | `ask` |
| `vetted-op-tracker-batch` | only a checked manifest of private-tracker writes, when the approved policy turns batching on (`batch` or `none`) | `ask` |
| `vetted-op-tracker-batch-unprompted` | the same, and only under a policy set to `none`; refuses any other policy before reading the manifest | `ask` (`allow` only on the adopter's explicit `private_tracker_writes = "none"`) |
| `vetted-op-git` | only the git operations the sandbox blocks, plus `git-pr-create` | `ask` |
| `vetted-op-cloud` | only fixed cloud reads scoped by the approved policy | `ask` |
| `vetted-op` | yes | `ask` |

**Never propose an `allow` on `vetted-op`.** It is tempting, because
the policy declares a read-only caller and the invocation names it.
That reasoning is wrong: `--caller` is an argv string chosen by
whoever runs the command, so an `allow` on the write dispatcher
grants every operation in the catalogue no matter which caller the
example names. The read dispatcher needs no such trust — it refuses
writes structurally.

```jsonc
"permissions": {
  "allow": [
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)",
    // adds or removes one upstream label; refuses every guarded one (CI, merge, release)
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label *)"
  ],
  "ask": [
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch-unprompted *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git *)"
  ],
  "deny": [
    // `Edit(path)` is the path rule for every file-writing tool — Write and
    // NotebookEdit included. A `Write(path)` rule is NOT matched by the file
    // permission check; do not add one alongside, it reads as a second layer
    // that is not there.
    //
    // Protect the dedicated cloud folders and the user's ordinary CLI profiles.
    "Read(~/.config/apache-magpie/**)",
    "Edit(~/.config/apache-magpie/**)",
    "Read(~/.aws/**)",
    "Edit(~/.aws/**)",
    "Read(~/.config/gcloud/**)",
    "Edit(~/.config/gcloud/**)",
    "Read(~/.azure/**)",
    "Edit(~/.azure/**)",
    "Bash(aws *)",
    "Bash(gcloud *)",
    "Bash(az *)",
    // the operation catalogue — the read `allow` rests on its shape
    "Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)",
    // the fixed path the rules name, which points into that catalogue
    "Edit(~/.claude/magpie/**)",
    // the policy naming which caller may run which operation
    "Edit(.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(~/.config/apache-magpie/vetted-ops/**)",
    "Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-local/tools/vetted-ops/**)"
  ]
}
```

Allow the one launcher form, and add it to `sandbox.excludedCommands` too (`"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *"`).
The launcher `~/.claude/magpie/vetted-ops/launcher/vetted-op` is the only way to start a dispatcher:
it points uv at the protected cache `~/.local/share/apache-magpie/vetted-ops/uv-cache/current`, which the sandbox cannot write,
so a sandboxed command cannot change the environment the dispatcher runs.
Rules for the older `uv run --project ~/.claude/magpie/vetted-ops …` and `uvx --from ~/.claude/magpie/vetted-ops …` forms no longer match any call; propose removing them.

The launcher refuses to run until that cache directory exists and the operator can write it.
The plugin's `SessionStart` hook creates it: it makes one directory per plugin version under `~/.local/share/apache-magpie/vetted-ops/uv-cache/` and points `current` at the newest.
If the launcher stops and names `mkdir -p ~/.local/share/apache-magpie/vetted-ops/uv-cache/current`, start a new session so the hook runs, or have the operator run that command in their own terminal;
the sandbox denies writes under `~/.local/share/apache-magpie/`, so neither the agent nor a `!` command can create it.

Add `vetted-op-label`, `vetted-op-tracker`, `vetted-op-tracker-batch`, `vetted-op-tracker-batch-unprompted`, `vetted-op-git` and `vetted-op` to `sandbox.excludedCommands` as well, one launcher entry each
(`"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label *"`,
`"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker *"`,
`"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch *"`,
`"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch-unprompted *"`,
`"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git *"` and
`"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op *"`):
their writes need a `gh` that can verify TLS, which a sandboxed one cannot,
and a sandboxed `vetted-op` cannot even read `~/.claude/magpie/` to start.
`vetted-op-label` is the one write dispatcher on `allow`: it runs only the four label writes, and refuses every label a guard matches
(the framework's defaults, `ci`, `test`, `merg`, `release`, `backport`, `deploy`, plus the policy's own), even one the policy lists,
so a label that starts CI or a merge still goes through `vetted-op` and its prompt.
An operator who wants every label change confirmed moves its rule to `ask` instead; the `vetted-op *` ask rule does not match it.
`vetted-op-git` does what cannot happen inside at all: an SSH push gets no connection through the sandbox's proxy,
and a linked worktree's administrative directory is read-only there.
Excluding them is acceptable because every operation is a fixed `gh` argv with no shell
and bodies come only from the workspace, so they reach less than the bare `gh *` already excluded;
`vetted-op-tracker` is further closed to the tracker procedures, and the two batch entry points to a checked manifest of them and the other private-tracker writes.
**All five stay in `ask`, never `allow`**, so each write (or each batch) keeps its confirmation;
`sandbox-lint` fails an exclusion that has lost its `ask`.
The one exception is the adopter's to make, never the agent's to propose unprompted:
a project whose approved policy sets `[approval] private_tracker_writes = "none"` may move the `vetted-op-tracker-batch-unprompted` rule, and only that one, to `allow` (never `vetted-op-tracker-batch`, which also runs `batch` policies), after reading what that gives up in the
[batch design note](https://magpie.apache.org/docs/designs/2026-11-26-vetted-ops-batch-tracker-writes/#how-approval-maps-to-harness-prompts).

**Cloud reads.** Add `"~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *"` to `sandbox.excludedCommands`.
Keep it in `ask`. Only a maintainer who has reviewed the read catalogue may move this exact rule to `allow`.
The parent deny on `~/.config/apache-magpie/**` covers every provider under `cloud/`.
Keep the provider CLIs inside the deny rules and check the installed agent-guard `cloud-cli` rule
with [verification check 9](../isolated-setup-verify/conditional-checks.md#check-9--the-vetted-ops-split-and-exclusion).
Leave cloud reads disabled if those checks fail.

Before the user approves the policy, propose the grants the installed skills use.
Run the caller-grant comparison of [`setup reconcile` check 3a](../setup/reconcile.md#the-sweep): every installed
skill whose caller the README's `[callers]` example names gets the operations listed there, among them the
`git-*` publishing steps and `pr-add-label`, and a caller that opens and labels pull requests gets the repository's
taxonomy labels, discovered with `gh label list`, proposed by name in `[values] upstream_labels`.
A policy granting the Vulnogram operations (`cve-record-fetch`, `cve-record-update`, `cve-allocate`) also gets `pmcs = ["<pmc>"]` in `[values]`, with `<pmc>` the project's `cna_private_owner`, so a session can never use a token the user holds for another PMC.
Show each proposal as a TOML diff; the policy is `Edit`-denied to the agent, so the user applies it.

Outside the sandbox, every dispatcher, reads included, acts only on a policy the user approved:
a byte-for-byte copy in `~/.config/apache-magpie/vetted-ops/`, which the agent cannot write.
Ask the user to review the project's policy and approve it **in their own terminal** (a `!` command runs sandboxed and cannot write there),
and to repeat it after every change to the policy:

```bash
mkdir -p ~/.config/apache-magpie/vetted-ops && cp .apache-magpie-overrides/tools/vetted-ops/config.toml ~/.config/apache-magpie/vetted-ops/<project>.toml
```

Prefer the command `vetted-op-read approval-status` reports in `approve_command`, `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-approve` run from the checkout: it shows the policy, asks, and writes the copy under the main checkout's name, which worktrees reuse while their policy matches ([the naming rule](../../../../tools/vetted-ops/README.md#configuration)). The `cp` above is the by-hand equivalent.

Never write that directory yourself, and never suggest a symlink instead of a copy: a link back into the repository re-trusts a path the agent can reach.

The rules name the fixed path `~/.claude/magpie/vetted-ops`, never the
versioned plugin-cache directory. The plugin's `SessionStart` hook points
that path at the installed version every session, so an upgrade needs no
rule change. **Never write a rule with `*` in place of the plugin
version.** A `*` also matches spaces, so it approves — and, in
`excludedCommands`, runs unsandboxed — a command with extra `uv` options
spliced in at that position (`--with <any package>`, a second `--from`).
If an adopter's settings still carry the versioned `*` form, replace it
with the fixed path.

Tell the operator plainly what this buys and what it does not:

- The catalogue is protected twice — by these rules, and by the
  plugin cache sitting outside every `sandbox.filesystem.allowWrite`
  root, so sandboxed Bash cannot write there either.
- The policy TOML is protected **once**, and that is tolerable only
  because the read dispatcher ignores policy when it refuses a
  write. Editing the policy can widen which repo is *read*; it
  cannot turn a read into a write.
- Writes are not unattended. They keep the harness confirmation —
  the dispatcher bounds their *shape*, not the operator's decision
  to make them.

Do not describe per-caller scoping as isolation. It is
least-privilege hygiene for a cooperating skill, and it is worth
having for that, but it stops nothing that chooses to name a
different caller.

## Step V.1 — Read-only vetted ops MUST never prompt

This is not optional. No `vetted-op-read` invocation may ever prompt, in
any form: bulk skills run it from background gatherer agents, which cannot
surface a prompt, so each prompt is a silent denial and the sync returns
partial results nobody can verify. Rationale and the full shape:
[`docs/setup/secure-agent-setup.md` → Read-only vetted ops never prompt](https://magpie.apache.org/docs/setup/secure-agent-setup/#read-only-vetted-ops-never-prompt).

Resolve `$HOME`, read every settings scope (user, project, project-local,
and managed where readable), and propose the exact edit for each gap. The
operator applies it; never write a settings file on your own.

1. **Allow the launcher.** `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)`
   MUST be allowed:
   one rule, in the committed project `.claude/settings.json` (as in the
   framework's own) or in user scope. The literal `~` is the only spelling:
   the agent-guard `vetted-ops-spelling` guard refuses an expanded home path,
   so no absolute-path rule is needed. If an earlier run left
   `<resolved $HOME>/.claude/magpie/vetted-ops` allow rules or exclusions,
   propose removing them.
2. **No ask rule.** Propose removing every `permissions.ask` rule, in any
   scope, that matches a `vetted-op-read` launcher command —
   a broad rule such as `Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op *)` counts. An ask rule prompts even when
   an allow rule matches.
3. **Read block off.** If `permissions.blockReadsOutsideWorkingDirectories`
   is `true` in any scope, propose removing it (or setting it `false`). With
   it on, every call prompts, because the check cannot resolve the literal
   `~` the commands spell, and no `allow` rule overrides it. Never offer an
   `additionalDirectories` entry or `/add-dir` for the checkout instead (see
   item 7). Say plainly that Bash stays
   sandboxed and the credential `Read` denies still apply. If managed
   settings force it on, the imperative cannot be met on this machine:
   tell the operator, and that bulk skills must not run their gatherer
   agents there.
4. **Tamper protection.** The three `Edit` deny rules above MUST be present,
   in the project settings or in user scope; propose any that is missing.
   They are what makes the unprompted read safe.
5. **Exclusions for the launcher.** `sandbox.excludedCommands` keeps
   the `vetted-op-read` and `vetted-op-tracker` launcher entries, spelled
   with the literal `~`. Without them an allowed call runs inside the sandbox,
   where its `gh` cannot verify TLS: a silent failure again.
6. **The spelling guard.** The agent-guard plugin MUST be installed, so its
   `vetted-ops-spelling` guard turns an expanded spelling into a refusal that
   names the `~` command, instead of a sandboxed call that fails silently.
7. **The checkout is not a working directory.** No
   `permissions.additionalDirectories` entry in any scope may cover
   `$HOME/.claude/magpie` (that path, its `~` spelling, anything inside it
   such as `~/.claude/magpie/vetted-ops`, or a parent such as
   `$HOME/.claude` or `$HOME`). A working directory is writable to sandboxed
   Bash, and item 5's exclusions run that checkout outside the sandbox.
   `sandbox-add-project-root.sh` removes the `~/.claude/magpie` entry it once
   added from each worktree's `settings.local.json`; propose the hand edit for
   any other covering entry, naming the file.

This covers the read dispatcher only. `vetted-op-tracker`, `vetted-op-git` and `vetted-op`
are excluded but stay in `ask`, never in `allow`.

## Step V.2 — The read-only gatherer agent (Claude Code)

Bulk skills fan out one background agent per item.
A general-purpose agent has `Bash`, `Edit` and `Write`, and reads content written by outsiders:
the read-then-act exposure Step V.1's unprompted reads should not widen.
The framework ships two agents, selected by the reads the dispatch needs.
`pr-management-code-review` prefetch uses
[`magpie-gatherer-offline`](../../../../tools/agent-isolation/agents/magpie-gatherer-offline.md),
with exactly `Read`, `Grep` and `Glob`, no Bash, MCP, web or write tool, and no hooks.
If it is unavailable, code-review disables prefetch and assesses the saved reads in the parent.
`pr-management-stack-review` layer readers still use the remote-read agent,
[`tools/agent-isolation/agents/magpie-gatherer.md`](../../../../tools/agent-isolation/agents/magpie-gatherer.md):
`Read`, `Grep`, `Glob` and `vetted-op-read` as its only Bash.
It has no `Edit`, `Write`, MCP tool or general Bash, and it runs on the session's model.
The `tools:` line is not trusted alone: a `PreToolUse` hook in the agent's own frontmatter denies every Bash command but `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read …`, with no chaining, redirection, `--config` or `--policy-from`; `--save` writes only into the workspace's marked `saved/` directory.

Claude Code only; install the remote-read gatherer only after Step V.1 passes, or its dispatcher reads are silently denied.
The offline gatherer does not need a dispatcher grant.
On another harness, report **n/a**.

1. Propose copying both files to the user scope, `~/.claude/agents/magpie-gatherer.md` and `~/.claude/agents/magpie-gatherer-offline.md`,
   from copies no sandboxed agent can have changed, since the remote-read agent's hook runs outside the sandbox:
   on a marketplace install, the installed `magpie-security-tools` plugin, through its stable link
   (`mkdir -p ~/.claude/agents && cp ~/.claude/magpie/security-tools/agent-isolation/agents/magpie-gatherer.md ~/.claude/magpie/security-tools/agent-isolation/agents/magpie-gatherer-offline.md ~/.claude/agents/`;
   the plugin cache it resolves to is not writable from the sandbox, and the tamper rules above deny `Edit(~/.claude/magpie/**)`);
   in the framework checkout, each of the two files through the installed plugin's verified-copy helper
   (`~/.claude/magpie/security-tools/agent-isolation/verified-copy.sh --mode 0644 . tools/agent-isolation/agents/magpie-gatherer.md ~/.claude/agents/magpie-gatherer.md`,
   and the same for `magpie-gatherer-offline.md`),
   which refuses a modified, untracked or ignored file and one that differs from freshly fetched upstream `main`;
   never the checkout's own copy of the helper, and with no plugin link the copy goes to the user
   ([where a copy is installed from](../isolated-setup-update/script-inventory.md#where-a-copy-is-installed-from)).
   Never copy them from `<framework>` on a marketplace install: that tree under `~/.cache/apache-magpie/framework/`
   is writable from the sandbox.
   It must be a user-scope agent, not a plugin agent: Claude Code ignores a plugin agent's `hooks`, `mcpServers` and `permissionMode`, and a plugin-wide hook matching the agent's name would match any agent that takes the name.
   The operator runs the copy; never write it yourself.
2. **Tamper protection.** Propose `Edit(~/.claude/agents/**)` in the user-scope `permissions.deny`.
   An agent file's hooks run outside the sandbox, and its `tools:` line decides what the fan-out may do, so no agent may rewrite it with its file tools.
   The operator updates the copy from a terminal.
3. If a file is already there and differs, show the diff and let the operator choose;
   a local edit that adds a tool, a hook or a `model:` line changes what the fan-out can do and is theirs to keep or drop knowingly.
4. Say that a session started before the copy does not see the agent: it takes effect in the next session.
