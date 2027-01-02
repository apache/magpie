<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Vetted command surface

**Status:** partial — the dispatcher ships; per-scope enforcement does not.

**Capability:** substrate:sandbox

## Problem

[RFC-AI-0002 Layer 3](../../../docs/rfcs/RFC-AI-0002.md) forces confirmation on
outward-visible actions with wildcard rules — `Bash(gh issue edit *)`,
`Bash(gh api * -X *)`, and so on. The wildcard is what makes the rule safe (an
unbounded argument surface cannot be pre-approved) and also what makes it
expensive: a maintainer sweeping thirty trackers answers a hundred prompts, and
the hundredth gets less attention than the first.

Prompt fatigue is a security failure, not an ergonomics complaint. A posture that
is correct but unusable degrades into a posture that is bypassed.

## Approach

The optional [identity adapter](../../agent-identity/README.md) binds validated catalogue
dispatches to the calling instance, including Git, cloud and each batch entry.
Print-only previews skip binding. Procedure, wiki and approved Git dry runs can still read
remote data and bind before execution. A resumable batch reports the refused entry for
resumption. Cloud plans bind every read before opening the provider session and refuse
the whole plan if any binding fails. A native HTTPS read can carry a
short-lived assertion for that exact origin and operation on the first request only.
Subprocess backends get no assertion. All existing approval gates still apply.

Replace the wildcard, not the confirmation. Route forge actions through a
dispatcher whose operations are a **closed catalogue** of fixed shapes:

- parameters are typed and validated; none may start with `-`; an anchored
  check matches the whole value (`fullmatch`), so a trailing newline is
  refused, in the operations, the git operations and the policy loader alike
  (#2270, #2314);
- every parser (the four dispatchers, both batch dispatchers,
  `vetted-op-checks` and `vetted-ops-codex-rules`) sets `allow_abbrev=False`,
  so a long option is matched by its exact spelling, as the pre-parse checks
  assume, and a prefix such as `--call` for `--caller` or `--policy-f` for a
  second `--policy-from` is a usage error (#2363, #2386);
- builders return `list[str]` executed without a shell for forge operations, or a request descriptor executed via Python stdlib `urllib.request` for HTTP read operations;
- the repository is policy, never a parameter;
- value-bearing parameters (labels, milestones, assignees, columns, close
  reasons, the Vulnogram PMC) must appear in adopter-declared enums;
- free text reaches the forge only by file reference, and the file must sit
  inside a declared workspace, reached with no symlink on its path;
- GraphQL documents are *named*, not supplied: the caller picks one of the
  allowlisted queries shipped with the dispatcher, which supplies the text and
  fills owner/name from policy.

A bounded effect set can be `allow`ed once. Widening it is a reviewed code
change.

Shipping implementation: [`tools/vetted-ops`](../../vetted-ops/README.md).

**Wiki page stores** (#2669).
The private tracker's wiki holds two page kinds, reports (`reports/report-<name>.md`) and release plans (`release-plans/release-plan-<plan>.md`), through one `WikiRunner`.
A `Store` names each kind's folder, page prefix, commit message and name rule, and a runner admits only its own store's `git add` path and commit message,
so neither kind can write the other's pages.
A release plan's body carries one fixed `release-plan` block (`cut_date`, `release_manager`, `trackers`), validated before any git call on a write and parsed on a read, which prints those fields plus the rendered block's hash: a plan is data, never an instruction.
Only a block that renders as the plan counts (not one inside another fenced block or an HTML comment), and a write to an existing page replaces only its block, keeping the notes around it.
`release-plan-put` runs on `vetted-op-tracker` behind confirmation, the reads on `vetted-op-read`; the write needs a private tracker with its wiki enabled, as for reports.
`release-prepare` is granted `release-plan-get` and `release-plan-put` and alone creates plans; `security-issue-sync` adds trackers to an existing one.
`release-plan-get` also returns that rendered block's SHA-256 as `block_hash`. A put may pass it with
`--expected-block-hash` to refuse a changed block, and may pass `--update-only` to refuse a missing page;
both guards are optional so the unguarded command remains create-or-update for existing callers.

**Public planning-issue plans.**
The release-plan store's second backend, `upstream-issue`, is the issue on `<upstream>` labelled `release-planning` whose milestone title is exactly the plan name.
`release-plan-issue-get <plan>` reads it through one fixed GraphQL document that is not registered as a `gql-*` operation,
and an operation's `render` step (allowed on `gh` reads only, applied to printed and `--save`d output alike) prints the parsed `cut_date` and `release_manager`, the issue URL and the milestone's progress, never the body.
The block is parsed with the wiki plan's parser, and a `trackers` line is refused: a public plan never lists tracker issues.
An issue whose `authorAssociation` is not `OWNER`, `MEMBER` or `COLLABORATOR` is refused with its URL, since its author could change the fields after it was filed.
No issue is the same "no release plan" refusal as the wiki read; two labelled issues are refused with both URLs.
The backend has no write operation.

**Public Discussions archive reads.**
Five `discussions-*` operations implement the mail-archive verbs through the
`discussions` backend, which cannot register a write.
They run the adapter shipped beside the installed dispatcher, not a caller-selected
tool, with `[repos] upstream` and optional `[values] discussions_category` pinning the
channel. Fetch takes a discussion number, not a URL or global node ID.
Arguments cannot override the host, queries or default request/message budgets.
The child environment keeps GitHub token variables and the account's default stored
credentials, but drops Python/uv and gh configuration-directory overrides.
The installed plugin includes the standalone adapter without workspace-only dev dependencies.

**Where the policy is read from** (#1787).
Without `--config`, the dispatcher reads the committed
`.apache-magpie-overrides/tools/vetted-ops/config.toml` first, then
`tools/vetted-ops/config.toml` in a personal layer, so a maintainer whose
project has not adopted Magpie can still run the security skills.
A personal layer counts only in a shape the sandbox profile's deny globs
cover (`//**/.git/**/apache-magpie/…`, `//**/.svn/apache-magpie/…`,
`//**/.apache-magpie-local/…`), and a policy reached through a symlink
anywhere on its path, or that is not a regular file, is not read.
The personal policy supplies data only and grants nothing `--config` could
not; `setup config` drafts it, the user saves it.

**Every entry point acts only on an approved policy** (#1957).
`vetted-op-read`, `vetted-op` and `vetted-op-tracker` run outside the sandbox, so a policy they
act on must be one the agent cannot write.
They refuse `--config` whenever an operation runs; a dry run, `policy` and
`list-ops` publish nothing and keep it.
A procedure or wiki dry run still runs its reads, so it refuses `--config` and needs the approved policy too.
They act on the discovered policy only when it is byte-for-byte a `.toml` the
user placed in `~/.config/apache-magpie/vetted-ops/`, because discovery starts
from a working directory the agent picks.
That directory sits outside every sandbox-writable root and is `Edit`-denied,
and its home comes from the password database, not `$HOME`.
`vetted-op-read` follows the same rules as the write entry points: it refuses `--config` when an operation runs and reads only through the discovered, approved policy, `[endpoints]` included.
A read against another repository names that repository's checkout with `--policy-from`, which must be listed in the operator's `operator-git.toml` and hold an approved policy.
Only the checkout's own copy approves, `~/.config/apache-magpie/vetted-ops/<project>.toml` (#2394, #2402 named it after `short_name`, which two projects could share):
`<project>` is the main checkout's basename, lowercased (a plain slug, else `policy`, because it is agent-chosen text that lands in a command the user runs), then `-` and the first sixteen hex digits of the SHA-256 of its resolved path.
The main checkout is authoritative: a linked worktree resolves to it and acts while its policy is the same bytes as the main checkout's approved one, and only the main checkout's policy is ever approved (from a worktree, `vetted-op-approve` approves the main checkout's), so a branch that changes the policy cannot replace the approval the others rely on; a bare repository's worktree stands on its own.
A copy under any other name approves nothing, so a stale or another checkout's copy cannot keep or lend an approval.
`policy_source.checkout_root`, `approved_copy_name` and `is_approved` decide it, so agent-guard's advice agrees with the dispatchers.
The user approves with `vetted-op-approve`, run in their own terminal from the checkout: it shows the policy or its diff against the approved copy, asks, and writes the copy; it refuses without an interactive terminal and is never sandbox-excluded.
One narrower path adds grants without a terminal: `vetted-op-grant add <caller>:<operation> …` (sandbox-excluded, on `ask`, never `allow`) adds only operations the installed package's copy of the README's `[callers]` example (`caller_grants.toml`, kept equal by a test) grants a caller the policy already declares, without a condition, and writes the same bytes to the policy and its approved copy; it refuses, writing nothing, unless the policy is byte for byte the approved copy, and the result must parse to the old policy plus exactly those operations. `vetted-op-grant plan` lists what is missing, with the example's reason for each, from the sandbox, started as `uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-grant plan`: the launcher's protected cache is not writable there, so agent-guard lets that one uv spelling through, as it does `vetted-op-checks`'s.
It reads the policy by its full path, not with the component walk every write and approval uses: the secure setup's sandbox refuses to open the account home on the way down, although the checkout under it is readable, and `add` reads the policy strictly again, outside the sandbox, before it acts.
The refusal prints that command with the `cd` filled in, plus the equivalent `cp`; `vetted-op-read approval-status` reports it as `approve_command` (or, in a worktree whose policy differs from the main checkout's, a `note` instead), so skills show it instead of deriving the name.
Discovery, the personal-layer shapes and the `--policy-from` checkout checks are decided in one module, `policy_source.py`, which the CLI, the batch dispatcher and `vetted-op-git` share (#2499).
It imports only the standard library, so agent-guard carries a generated copy (`tools/agent-guard/src/agent_guard/policy_source.py`), written by `tools/dev/sync-policy-source.py`;
its `check-policy-source-sync` pre-commit hook and `tests/test_policy_source_parity.py` fail when the copies differ.
No guard module imports that copy yet.
`safe_read.py` opens every policy and body one path component at a time from
the checked descriptor, following no symlink, and a `workspace` with a symlink
on its path is refused.

The HTTP read backend (`http-read`, which implies `writes=False`) carries the
security-data lookups the adapters used to spell as raw `curl`: four OSV.dev
operations (`osv-get-vuln`, `osv-query-package`, `osv-query-commit`,
`osv-query-batch`) and `cve-check-published` against CVE Services. URLs are
built from closed templates over `[endpoints]` bases the policy declares, which
must be `https://`; parameters are validated against `..` and shell
characters; responses stream to stdout, never to a file; and `urllib.request`
honours `HTTPS_PROXY`, so the egress gateway still applies (#1326). The
`tools/osv/` and `tools/cve-org/` recipes, and `security-issue-sync`'s
cve.org check, invoke it through the same `uv run --project
~/.claude/magpie/vetted-ops vetted-op-read …` spelling every permission rule
and sandbox exclusion names — a bare `vetted-op-read`, or the in-repo
`tools/vetted-ops` copy, would miss the allowlist and prompt or run sandboxed
(#1339). No rule names the in-repo copy: it is agent-editable, so excluding it
would run editable code outside the sandbox.
Two spellings are recognised, and each is both allowed and excluded from the
sandbox: `uv run --project … vetted-op-read` and `uvx --from … vetted-op-read`,
the form the read-only gatherer agents use (#1393). Before #1393 only the
`uv run --project` form was excluded and neither was allowed, so every
gatherer read prompted. The adopter install now carries these read `allow`
entries into the settings merge and the update skill diffs them; `vetted-op`
(writes) stays on `ask`.

The GitHub Advisory Database reads (`ghsa-get`, `ghsa-find-cve`, `ghsa-list-package`, and `ghsa-query-packages`) use `gh api --hostname github.com --method GET` through the same read dispatcher.
`ghsa-get` returns one advisory object.
The CVE lookup and both package reads use `--paginate --slurp` to return an array of pages, each an array of advisories.
The CVE lookup includes withdrawn advisories, which callers can identify by `withdrawn_at`.
The package reads share OSV's `[values] ecosystems` policy list and map the ecosystem to GitHub's name.
They exclude withdrawn advisories and require a final `advisory_type` argument of `reviewed` or `malware`, passed as `type` to GitHub.
Check a package with one request per type.
The version query validates each comma-separated `name@version` and passes the list as a raw field so `gh` encodes it.
See [the adapter](../../ghsa/tool.md).

The `procedure` backend carries the tracker read-modify-write updates that
`tools/github-rollup` and `tools/github-body-field` do outside the sandbox:
`rollup-append`, `rollup-amend-latest`, `rollup-fold` and `body-field-set`
(writes), and `body-field-get` (a read). The builder returns a plan bound to one
of five fixed procedures; the procedure reads the rollup comment or the issue
body in-process and makes its writes through a runner that permits only `gh`
calls with no shell, `gh issue view|comment|edit` with `--repo <tracker>`, and
`gh api` paths under `repos/<tracker>/` (plus the fixed `gh api user` login
read), with bodies on stdin and no `@file` fields. An operation declared
read-only gets a runner that refuses every write. The parsing and composing
modules are vendored byte-for-byte from the two tools, with a test that fails
on drift, because the dispatcher installs without them.
The runner also refuses a `gh api` call that names its own repo or host, a
path that traverses, a method other than `GET`, `PATCH` or `DELETE`, and a
`gh issue --body-file` other than `-`, so no procedure makes `gh` read a local
file.
The dispatcher refuses a plan bound to any repository other than the policy's
tracker.
`rollup-amend-latest` refuses when the latest entry carries a different action
or holds a nested `<details>` block,
or when an earlier entry is missing its `</details>`,
and `rollup-fold` refuses the rollup comment itself or a comment that belongs
to another issue, and deletes the folded comment only after the append
succeeded.
Skills write with `vetted-op-tracker --caller <skill> rollup-append|rollup-amend-latest|rollup-fold|body-field-set …`
and read a field with `vetted-op-read --caller <skill> body-field-get …`;
the `github-rollup` and `github-body-field` uv CLIs remain for use outside the
sandbox (#1448).
`body-field-get` and `body-field-set` use the vendored copy of
github-body-field's parser (kept byte-identical, with a parity test), so
they refuse a field readers could disagree on, and `body-field-set`
refuses a rewrite that would change any other field (#1672).
On stdout, `body-field-get` prints the one value and `rollup-append` /
`rollup-amend-latest` print the rollup comment's URL (`…#issuecomment-<id>`),
so a caller can link to the entry without reading the rollup (#1451).
The security skills are the first callers (#1451), and the policy example
grants each security caller exactly the tracker operations it uses.
The CVE JSON refresh needs no operation of its own: the skills save the issue and the roster
with `vetted-op-read --save … issue-view` / `collaborators`, run `generate-cve-json` in the sandbox on those files
(`--issue-json`, `--collaborators`, `--attach --output-body`, which never call `gh`),
and write the body back with `issue-edit-body`;
the policy example grants those to `security-issue-sync`, `security-cve-allocate` and `security-issue-deduplicate`.

A third entry point, `vetted-op-tracker`, refuses every operation except the
procedure ones before it reads the policy — the same shape as
`vetted-op-read`'s write refusal. It is excluded from the sandbox, because the
procedures' `gh` must verify TLS, and kept on `ask`, never `allow`.
`vetted-op` is excluded too, through the launcher, and likewise never
`allow`ed (#1956): a sandboxed `vetted-op` cannot read `~/.claude/magpie/` to
start, and every operation is a fixed `gh` argv with no shell and bodies read
only from the owner-only workspace, so it reaches less than the bare `gh *`
exclusion.

A read too large to carry through the agent's context goes to a file:
`vetted-op-read --save NAME` writes a read operation's output to
`<workspace>/saved/NAME` and prints one JSON line (`saved`, `bytes`), so a
sweep's pages reach a deterministic tool such as `tools/pr-management`
without passing through the agent (#1570).
Writes and procedures refuse it, and `NAME` is a single path component.
Each `--save` also prunes `saved/` entries older than `saved_retention_days`
(under `[values]`, default 7 days): only regular files and symlinks the
caller owns, relative to the same `saved/` descriptor, never following a
link; the marker, dot-files, subdirectories and the file just written stay
(#2183).
Body and title files are removed from the workspace once their write
succeeds (#2163).
A refused title-file parameter (`issue-create-labeled`, `wiki-page-put`, the Vulnogram allocation) says "title file", not "body file",
and a value that is not a path is told the parameter is the path of a file holding the title, with a workspace file to write it to (#2735).
Because `vetted-op-read` runs outside the sandbox and a policy's `workspace`
does not prove who may write there, `--save` writes only into a `<workspace>/saved/`
directory that already exists and holds a regular `.vetted-ops-save` marker;
it creates neither, so it never reaches a directory the caller could not
already write.
The output goes to an exclusively created `0600` temporary file renamed into
place, opened with `O_NOFOLLOW`, so a planted symlink or hard link is
replaced rather than written through.

A skill family's operations may live in their own `ops_<family>.py` module
inside the `vetted_ops` package (`ops_code_review`, `ops_quick_merge`,
`ops_stack_review`, `ops_stale_sweep` today), registered like the core
catalogue; only modules shipped in the package load, so the catalogue stays
closed and adding one is the same reviewed change (#1579).

The dispatcher runs from the installed `magpie-vetted-ops` plugin, which ships
`tools/vetted-ops` without the workspace root, so the project must resolve
standalone: it declares no `dev` dependency group, because uv resolves every
group before running and `magpie-dev` resolves only through the root's
`[tool.uv.sources]`. Its tests take the shared toolchain from the root `dev`
group instead (#1357).

The plugin is part of every install's baseline, but installing it grants
nothing. The read `allow` rules and sandbox exclusions are a permission bypass
that is safe only inside the sandbox, so the isolated setup wires them (and the
Codex native rules) only where the sandbox is configured; without it every
vetted operation keeps its prompt, and verify treats such rules as a failure.

Permission rules and sandbox exclusions name the fixed path
`~/.claude/magpie/vetted-ops`, never the versioned plugin-cache directory. The
plugin's `SessionStart` hook advances that path on upgrade and keeps it in place
when a project loads an older version. It is `Edit`-denied alongside the catalogue. A `*` in place of the
version would also match spaces, approving a command with extra `uv` options
spliced in at that position; sandbox-lint rejects any Bash `allow` rule with a
`*` before its end.
The hook (`tools/vetted-ops/hooks/link-stable-path.sh`) only ever replaces a
symlink: a real file or directory at the path is left alone and reported. The
isolated-setup update and verify skills report a leftover versioned glob as
must-fix (#1406).
The fixed path must never be a working directory
(`permissions.additionalDirectories` or `/add-dir`): the sandbox makes working
directories writable to sandboxed Bash, and the exclusions run this checkout's
code outside the sandbox. `sandbox-add-project-root.sh` once listed it to stop
reads there prompting under `permissions.blockReadsOutsideWorkingDirectories`
(#1418) and now removes it; sandbox-lint fails on such an entry (see
[`agent-isolation-sandbox.md`](agent-isolation-sandbox.md)).
The read block cannot be satisfied for the dispatcher commands anyway: they spell `~`
literally, which the read check cannot resolve, so every call prompts while
the block is on, whatever the `allow` rules or working directories say.
Read-only vetted ops must never prompt, because background gatherer agents
cannot answer a prompt and each one becomes a silent denial. The required
shape is `vetted-op-read` allowed and excluded through the launcher on the
literal `~` base only, no `ask` rule matching a `vetted-op-read` command, the
read block off in every scope, and the three vetted-ops `Edit` deny rules present.
The install skill applies it (Step V.1), verify checks it (check 16), update
reports drift as must-fix, and sandbox-lint enforces it on the committed
settings. `vetted-op-tracker` and `vetted-op` keep their `ask`.
`vetted-op-label` is the one write entry point the shipped settings allow (and exclude):
it runs only `pr-add-label`, `pr-remove-label`, `repo-issue-add-label` and `repo-issue-remove-label`,
whatever the policy grants, and refuses any label a guard matches even when `upstream_labels` names it,
the framework's default guards always applying on top of the policy's `upstream_labels_guarded`;
such a label runs only through `vetted-op`, behind the prompt.
agent-guard reads its calls as `vetted-op` calls, so a contributed guard on `pr-add-label` (pr-triage's `mark_ready`) still holds;
sandbox-lint accepts its allow in the committed floor and requires `allow` or `ask` once it is excluded;
verify check 9 and the update drift check report it, and the Codex rules allow it.
Under Claude Code, `pr-management-code-review` prefetch uses `magpie-gatherer-offline` with only `Read`, `Grep` and `Glob`, no hooks and no dispatcher access.
If that grant is unavailable, the parent assesses the saved reads without prefetch (#2580).
`pr-management-stack-review`'s layer readers and the `security-issue-sync`
and `security-issue-triage` bulk-mode subagents fan out into a dedicated
read-only agent where it is installed (else `general-purpose`),
`tools/agent-isolation/agents/magpie-gatherer.md`: `Read`, `Grep`, `Glob`,
`vetted-op-read` as its only Bash, no MCP tool. A `PreToolUse` hook in
its own frontmatter denies every other Bash command, chaining,
redirection, `--config` and `--policy-from`, so the limit does not rest on the
`tools:` line. It is a user-scope agent (`~/.claude/agents/`), since
Claude Code ignores a plugin agent's hooks; install Step V.2 copies it and
proposes `Edit(~/.claude/agents/**)` in the user-scope deny list, verify
check 21 checks its tools, hook and that rule, update diffs it, and the
secure-setup fingerprint counts it.
For the security bulk modes the orchestrator reads each tracker's mail
(Gmail, PonyMail) and runs the local-clone and `<sm>` checks before the
dispatch, and inlines the results, since the agent has no mail tool.
Every call spells the base `~/.claude/magpie/<tool>` (AGENTS.md golden rule):
the agent-guard `vetted-ops-spelling` guard refuses an expanded home path,
`$HOME/…`, a quoted `~` or a relative checkout path for `vetted-op`, `vetted-op-read`,
`vetted-op-tracker`, both batch dispatchers, `vetted-op-git`, `vetted-op-cloud`, `vetted-op-grant` and `adversarial-review`, and
names the `~` command.
The vetted-ops dispatchers start only through the launcher, `~/.claude/magpie/vetted-ops/launcher/vetted-op <entry> …`:
the guard also refuses a `uv run --project` / `uvx --from` launch of one of them, since that reuses the sandbox-writable `~/.cache/uv`.
`vetted-op-checks` runs inside the sandbox and keeps its uv launch.
The `excluded-chain` guard covers the other half of the exclusion contract:
a sandbox-excluded command (a `~/.claude/magpie/…` `uv run --project` /
`uvx --from` launch, or an excluded user-scope script) runs outside the
sandbox only as the whole command line, so a chained, piped, substituted or
redirected line is refused with an instruction to run it alone
(`MAGPIE_ALLOW_CHAINED_EXCLUSION=1` overrides; #2142).
It accepts the `~` only bare and space-separated: a quoted or escaped `~`,
a quote after it, or the `--project=~/…` form leaves it unexpanded, so uv
gets a directory named `~` and the exclusion does not match. Because an
exclusion matches a command line by its start, the right spelling behind
`env` or `command` still runs sandboxed and is refused with the command to
run instead. The eval wrapper gets the same treatment: any spelling of
`magpie-run-evals.sh` other than the bare `~/.claude/scripts/…` path is
refused (override `MAGPIE_ALLOW_SCRIPT_PATH=1`), because it would run in the
sandbox and every eval case would error ungraded (#1691).
It also refuses an absolute path inside the working tree, and reads `uv`'s
options on either side of `run`. Under Codex it lets a `vetted-op-read`
through from the exact root Codex's own hook substitutes for `~` (the
registered `--stable-path`, else the account's home from the password
database), since Codex execpolicy cannot match `~`; any other root is one the
agent could have built and stays refused.

Under Claude Code and Codex, agent-guard's `vetted-ops-caller` rule (#2124) checks the honest case.
It reads the hook's `transcript_path` and refuses a `vetted-op`, `vetted-op-read`, `vetted-op-tracker`, `vetted-op-tracker-batch`, `vetted-op-tracker-batch-unprompted`, `vetted-op-git` or `vetted-op-cloud` launch whose `--caller` none of the running skills' files name.
The one exception is `maintainer-publish`, for a maintainer's own mid-session change alongside a running skill without widening that skill's grants; it stays behind `vetted-op-git` confirmation and the policy's fork, upstream, and `pr_base`.
In Claude Code the running skills are those invoked in the session, back to the last slash command that starts a skill; in Codex they are the skills of the newest explicit skill prompt, the injected `<skill>` instruction message, and a skill the model selects implicitly is not seen.
It allows when there is no transcript, when the transcript is in neither format, under another harness, when no skill was invoked, when a running skill is unknown, and when no running skill names a caller; a known skill that names no caller adds nothing to the allowed set.
Its override, `MAGPIE_ALLOW_ANY_CALLER=1`, is read from the hook's environment only, never inline.
The agent chooses its own skill invocation, so the rule catches an accidental caller swap, not a deliberate one (see Scoping below).
So a Claude Code skill that hands off to another invokes it through the `Skill` tool rather than running its steps inline.

**Project-board operations** (#2179, #2181).
A GitHub-backed tracker's Projects V2 board is kept through five operations
whose ids come from the policy (`board_project_id`, `board_status_field_id`,
`[values.board_columns]`): reads `board-item` and `board-items`, writes
`board-add-item`, `board-set-status` and `board-archive-item`.
A project that keeps a Product or Area field also declares its field id and
option table (`board_product_field_id` / `[values.board_products]`,
`board_area_field_id` / `[values.board_areas]`); the reads then report each
item's `product` / `area`, `board-set-product` and `board-set-area` set them to
a name the policy lists, and `board-clear-field` clears `status`, `area` or
`product`, only a field the policy configures.
`security-issue-sync` adds a missing item, moves it to the column its labels
call for and archives it once closed; its end-of-sync sweep archives anything
that is not a security tracker, keeping the board security-only
(`tools/github/project-board.md`).

**Repository-settings operations (#2920).**
`ops_repo_settings.py` reads and writes the policy's upstream repository configuration, with no repository parameter.
Reads cover rulesets, classic branch protection, environments and their deployment branch policies, secret and variable names (never values), Actions permissions and allowed actions, workflow token permissions, the fork pull request approval policy, merge options and `security_and_analysis`, immutable releases, Dependabot alert status and the viewer's permissions.
Writes go through `vetted-op` only and can add or tighten protection, never loosen it.
`ruleset-create` requires `enforcement: active`, and there is no ruleset update.
`environment-put` requires every key, `prevent_self_review: true`, one to six reviewers and exactly one branch-policy mode; it is not granted to `repo-hardening-apply`.
`environment-branch-policy-add` refuses a pattern that starts with a wildcard.
`repo-set-pr-option` sets `delete_branch_on_merge` and `allow_update_branch` only to true.
`actions-restrict-workflow-permissions` (read token, no pull request approvals) and `repo-enable-security-feature` (on only) take no loosening value.
Ruleset and environment documents are read from the workspace and checked before dispatch through the new `Op.validators` and `Op.check_body` hooks; bypass actors are limited to `RepositoryRole`, `DeployKey`, `Integration` and `OrganizationAdmin`.

**Release branches and the ASF actions allowlist** ([design](../../../docs/designs/2026-12-30-pin-release-branches.md)).
`branch-heads <pattern>` lists the upstream branches whose name matches a glob, each `{name, sha, committed}`, from the GraphQL `refs(refPrefix:"refs/heads/")` connection filtered client-side with `fnmatch`; it feeds the repo-hardening audit's live-release-branch list.
`pattern` follows the `[git] pr_base` branch-name rule plus `*`, and refuses `..`; `repo-tree` and `repo-file-text` keep the shared git-ref rule, which already reads `release/1.x` like `main` and refuses `..`.
`asf-allowlist` reads `actions.yml` of `apache/infrastructure-actions` raw, and `asf-allowlist-issues` the sub-issues of its #666 with only the comments whose first line carries Magpie's `<!-- magpie-h-asf-06:` marker; repository and issue are fixed in the operations, which take no parameter.
`asf-allowlist-report <sub_issue> <body>` comments on `apache/infrastructure-actions` only, refuses an issue the operation's own read does not find among #666's current sub-issues, and refuses a body whose first line is not `<!-- magpie-h-asf-06: <upstream> -->` for the policy's upstream (`Op.check_body` also receives `upstream_repo`).
That pre-post read runs through `ops.run_gh`, the runner the dispatcher's own `gh` calls use, so it reaches the same host with the same environment as the comment.
`repo-hardening-audit` is granted the four with `run-list`, `repo-tree` and `repo-file-text` (not `tags`, which no hardening step reads); `repo-hardening-apply` the two allowlist reads, never the report.

**Every skill carries the sandbox golden rule** (#2162).
The shared block `tools/dev/blocks/sandbox-golden-rule.md`, kept in sync by
`check-shared-blocks.py`, tells the agent that a step the sandbox blocks
becomes a vetted operation (`vetted-op-read`, `vetted-op`, `vetted-op-tracker`,
`vetted-op-git`) or a documented in-sandbox route, never a bypass or a wider
exclusion; if none exists it gives the user the one command and proposes
`setup-upstream-fix`.

## Scoping — what is real and what is aspiration

The dispatcher requires `--caller` and refuses operations outside that caller's
declared manifest. **This is least-privilege, not a security boundary.** Within a
session the agent is one principal and supplies `--caller` itself. It defends
against the wrong skill reaching for the wrong operation — including the
prompt-injection case where hostile issue text talks a read-only triage pass into
a state change — and not against a determined agent.

A real boundary requires the runtime to bind scope to permissions. Surveying what
exists today:

| Mechanism | Available? | Note |
|---|---|---|
| Plugin-declared permissions | No | No `permissions` field in a plugin manifest |
| Marketplace-declared permissions | No | Same |
| `permissionMode` on plugin agents | No | Explicitly unsupported, for security reasons |
| Subagent with a restricted `tools` list | **Partly** | Claude Code only |

The last row is the opening. A skill that delegates its write operations to a
subagent shipping a restricted `tools` list gets enforcement from the runtime
rather than from an honour-system argument. It is not portable: Claude Code
supports it, the only other shipping runtime adapter is Codex
(`experimental`), and the remaining runtimes are unimplemented extension points
per [`docs/adapters/registry.md`](../../../docs/adapters/registry.md).

The uv cache is protected (`docs/designs/2026-12-08-vetted-ops-uv-cache.md`, #2176, #2790): the `vetted-op` launcher sets `UV_CACHE_DIR` to the protected cache under `~/.local/share/apache-magpie/vetted-ops/uv-cache/`, which the sandbox cannot write, and the session hook publishes a versioned directory there.
When the launcher cannot reach that cache it fails closed: inside the sandbox (`SANDBOX_RUNTIME` set) it says the command ran there, where creating the directory cannot help; outside, it names the `mkdir -p` that creates it.
The launcher and the dispatchers look up `uv`, `gh` and `git` outside the project (the working directory, its checkout and a worktree's main checkout), the user's cache directories and the temporary directories, and take those directories off the `PATH` of everything they start (`vetted_ops/programs.py`); a program found only there is refused by path.
The settings, the skills' call sites, the agent-guard spelling rule and `sandbox-lint` use the launcher form only, so the parent `uv` of a vetted operation and the tools it starts no longer reuse the sandbox-writable `~/.cache/uv`.
`adversarial-review` and `cve-tool` have launchers of their own with the same shared code and a cache each; every launcher refuses a cache that leads to a directory the operator does not own or a sandboxed command can write.

## Future work

1. **Per-scope enforcement where the runtime allows it.** Ship write operations
   behind a subagent with a restricted tool list on runtimes that support it,
   keeping the dispatcher as the portable floor. Treat it the way
   [RFC-AI-0002 treats the push gate](../../../docs/rfcs/RFC-AI-0002.md): a
   harness-specific hardening layered on a harness-agnostic base, with the
   asymmetry stated rather than hidden.

2. **Generalise beyond the security family.** *PR management has landed* — 22
   operations covering list / view / diff / reviews, the label, milestone,
   assignee and reviewer edits, the three review verdicts, draft/ready, close,
   branch update, CI re-run and workflow approval, plus two allowlisted GraphQL
   queries (`pr-liveness`, `pr-review-threads`). *The issue family has landed* —
   ten `repo-issue-*` operations against the **upstream** repository, kept
   distinct from the `issue-*` operations that address the private tracker, with
   a test asserting the two never cross. Repo health, release management,
   mentoring and contributor growth remain; each needs its own operations and
   its own caller manifests, and none needs a second dispatcher.
   `pr-view` deliberately leaves the PR `body` out, so the pr-management sweeps
   do not load every PR description; `pr-view-with-body` returns the same fields
   plus `body`, against the policy-pinned upstream only, and is granted to
   `security-issue-import-from-pr`, which builds the tracker body from it (#1457).
   `pr-list-milestone` lists the upstream pull requests merged into a base under one milestone the policy admits (`milestones` / `milestones_patterns`), oldest merge first, with number, title, merge commit, merge time and labels:
   the list `release-backport-sync` replays onto a release line.
   The pr-management skills that now run their rules as code added the reads
   those rules consume, each meant to be saved with `--save`: the triage
   sweeps (open / label / author / review-requested) and one PR in a single
   paginated triage shape, the triage pre-flight, recent main-branch failures,
   the `action_required` run index, a head's workflow and check runs,
   commits-behind, a team's roster, and the stats open and closed reads
   (#1570); and per-family reads for quick-merge, pr-stale-sweep,
   stack-review and code-review (#1580, #1581, #1582, #1585).
   `issue-board-sync` reads one Projects board of the upstream's owner
   (`gql-board-items`) and the open upstream issues and pull requests with the
   boards each is on (`gql-board-open-issues`, `gql-board-open-prs`); its
   writes stay confirmed `gh` calls.
   Each search string is built by the operation with `repo:<upstream>` from
   policy first, so its parameter narrows a sweep and cannot re-aim it; this
   is a fixed shape, unlike the free-text search refused below.
   `pr-management-code-review`'s auto-merge path added `run-rerun`, for a run
   held in `action_required` that `workflow-approve` answers is not waiting for
   approval (#1951).
   It also reads `check-runs` for the head commit before proposing an
   approval, the secondary confirmation that real CI ran there (#2072); the
   read is the triage one, granted to `pr-management-code-review` as well.
   `pr-management-triage`'s recovery journal added two read-only operations,
   `pr-triage-recovery-state` (the PR fields a triage write changes, read
   before each write) and `pr-triage-comment-receipt` (one issue comment by
   numeric id, after a comment write), both against the policy-pinned upstream
   and granted to `pr-management-triage` (#2065).
   Workflow run ids and REST comment ids are database ids, already past ten
   digits, so they are validated with their own bound of 19 digits (any int64);
   issue and pull request numbers keep ten (#2264).
   Magpie's own policy and the README template also grant `pr-close` and `run-rerun` to `pr-management-triage`, for its closes and its cancel-and-rerun and 403 fallback (#2932).
   The README template also grants `pr-reopen` to `pr-management-triage`, so a close it confirms can be undone, or paired with a reopen where a project restarts CI that way.
   `security-issue-sync` reads a GitHub Security Advisory's comments with
   `advisory-comments` and posts a reply the reporter sees with
   `advisory-comment` (#1964).
   Read-only gatherers for `security-issue-sync` and `security-issue-triage`
   search the upstream repository with `repo-pr-search` and `repo-code-search`,
   so "was this already fixed upstream?" needs no raw `gh search` outside the
   dispatcher. Like `issue-search`, each pins the repository from policy and
   takes one plain-word `query`: one line, at most 200 characters, no `:`,
   no `(` or `)` and no uppercase `OR` / `AND` / `NOT` word (so no clause can
   be set apart from the pinned `repo:`), no leading `-`, after `--` (#2430).
   The README's caller example grants each security skill the reads its own
   docs run under its caller, so a gatherer never borrows another skill's
   caller: `security-issue-triage` reads its queue (`issue-list-label`),
   searches trackers (`issue-search`) and upstream (`repo-pr-search`,
   `repo-code-search`); `security-issue-import` reads a relayed GHSA
   (`advisory-view`, `advisory-comments`) and runs its duplicate search
   (`issue-search`, `issue-view`) and its Step 2c upstream search
   (`repo-pr-search`, which `security-issue-sync` also runs in Step 1b);
   `security-issue-invalidate` posts the closing GHSA comment
   (`advisory-comment`);
   `security-issue-sync` checks that a fix is on the release branch before it proposes `fix released` (`repo-file`);
   `security-issue-import` checks after a stopped batch whether a rollup entry of unknown outcome was posted (`issue-comments`, #3258).
   `pr-review-approve` takes the full hash of the reviewed commit and submits the approval for that commit, not for whatever the head is by then (#3462).
   `security-issue-import-from-scan` has its own caller for the import and
   triage steps it reuses: the open-tracker list (`issue-list-with-bodies`),
   the duplicate and precedent searches (`issue-search`, `issue-view`), the
   fixed-since-the-scan check (`repo-pr-search`, `pr-view`, `pr-diff`,
   `compare`) and the patch comment on a new tracker (`issue-comment`).
   `repo-issue-search` is the issue-only twin of `repo-pr-search`, under the
   same bounds; `setup-upstream-fix` runs both for its Step 3 duplicate search
   through `apache/magpie`'s own policy (`--policy-from <framework clone>`
   from an adopter repo), so the search never needs a raw `gh search`.
   `test_caller_grants.py` checks every `--caller` call in the repository's
   Markdown against that example.
   Three GitHub-only tracker scans replace the raw `gh` filters a bulk
   sync-import-triage run still prompted for: `issue-body-contains <ids>` (the
   trackers, open and closed, whose body holds any of several literal ids,
   without the bodies), `issue-comments-contain <number> <ids>` (the comments of
   one tracker issue holding any of them: the rejections-ledger check) and
   `issue-triage-replies <label>` (each open labelled tracker's latest
   triage-proposal comment and every comment after it, one GraphQL read of the
   tracker). `ids` is one comma-separated parameter of up to 50 identifiers
   under a strict pattern (a GHSA id, or 8-200 of `[A-Za-z0-9._@+=-]` with a
   digit), matched as literal substrings by `gh`'s `--jq`, so `issue-search`'s
   refusal of `OR` stands. `repo-file-text` is `repo-file` decoded.
   Both refuse a directory (list it with `repo-tree`) or a file the contents
   API does not return base64-encoded, by name rather than with jq's error
   (#2722).
   A repository `path` (`repo-file`, `repo-file-text`, `commits-by-path`,
   `cr-path-commits`) is checked segment by segment: a segment may start with
   a dot (`.github/CODEOWNERS`, `.asf.yaml`), while an empty segment and one
   made only of dots (`.`, `..`) are refused (#2721).
   `security-issue-import` gains those two id scans, `issue-list-label` (the
   ledger lookup) and the upstream reads `repo-code-search`, `cr-path-commits`,
   `repo-file` and `repo-file-text`; `security-issue-triage` gains
   `issue-triage-replies` and `cr-path-commits`, the existing path-history read
   rather than a duplicate.
   Keeping an unused CVE ID for the next issue adds no operation, only grants:
   the ledger lookup for `security-cve-allocate`, `-deduplicate`, `-invalidate`
   and `-sync`; `issue-comments-contain` and `issue-comment` for
   `security-cve-allocate`; `body-field-set` for `-deduplicate` and
   `-invalidate`; and `issue-remove-label` for `-deduplicate`.

   *Repo health, release management, contributor growth and mentoring have
   landed*, completing the pass over the families that touch the forge. They
   use `repo-view`, `repo-tree`, `run-list`, `run-view`, `release-list`,
   `release-view` and `user-profile`.
   `mentoring-welcome` reads the author association with `repo-thread-view`
   and uses `repo-first-thread-by-author` only for `NONE`.
   A family earns new operations only when it has a shape the catalogue lacks.
   `release-rc-cut` uses only the existing
   `tags` read in Step 0 and, after the Release Manager confirms it, the
   `repo-issue-comment` planning-issue comment, which runs through `vetted-op`
   and asks every time (#1518).
   `tags` lists every tag under a prefix, so the skill treats the RC tag as
   existing only on an exact `refs/tags/<version>-<rcN>` line (`rc1` also
   lists `rc10`).
   The README's caller example and Magpie's own policy grant
   `"release-rc-cut" = ["tags", "repo-issue-comment"]` (#1520).
   The security release check reuses `tags` and `release-list`:
   `security-issue-triage`, `security-issue-import-from-scan` and
   `security-cve-allocate` each list the upstream release tags under their
   own caller, so the README's caller example grants both to all three.
   The triage current-code check reuses `compare-behind` and
   `cr-path-commits` the same way, under `security-issue-triage`.

   Several shapes are refused rather than wrapped, and will stay refused:
   free-text search (`gh search issues` / `prs`, and GraphQL's `search(...)`)
   has no fixed shape;
   release publication and deletion is vote-gated and irreversible; and
   `gh run download` writes to local disk rather than to the forge, which is a
   different risk class entirely. All keep their `ask` rule. The catalogue
   covers the sweep, not everything — and **widening it must never widen the
   posture**, which is why `pr-merge` and `release-delete` are both absent.
   Tracker creation has since got a fixed shape: `issue-create-labeled` (GitHub
   only) takes `title` and `body` as workspace file paths through
   `Op.title_files`, so the dispatcher reads and validates the title and a dry
   run shows only its size, and a JSON array of 1 to 20 distinct policy-approved
   labels applied in the same request; it prints `number`, `node_id` and `url`
   (#1982).
   Opening a pull request, once refused for its free-text title, has a fixed
   shape in `vetted-op-git` (`git-pr-create`, below).

   Note what the PR family deliberately does *not* include: there is no
   `pr-merge`. Merging is this framework's deferred Agentic Autonomous mode —
   `pr-management-merge-candidates` prints a merge command for the maintainer rather
   than running one — so a vetted merge operation would hand the agent the one
   capability the surrounding design withholds. **Widening the catalogue must
   not widen the posture**, and that constraint binds every family added next.
   `pr-management-code-review` enabling auto-merge does not change this: it runs
   the rendered `gh pr merge --auto` directly, which stays on `ask`, not through
   the dispatcher (#1951).

3. **Adapter parity.** Forge operations are `gh`-shaped today (HTTP read operations
   now ship alongside them via a stdlib backend). The forge is already an
   adapter axis (`github`, `jira`, `bitbucket`, `sourcehut`, `fossil`), so the
   catalogue should eventually resolve its builder per configured forge rather
   than assuming one.

4. **Close the loop with `permission-audit`.** Once a repo routes through the
   dispatcher, its wildcard `ask` rules become dead weight;
   [`tools/permission-audit`](../../permission-audit/README.md) is the natural
   place to detect and offer to remove them.

## Batches of private-tracker writes (`vetted-op-tracker-batch`, `-unprompted`)

A bulk run makes dozens of private-tracker writes, and each vetted call is one permission prompt.
When the approved policy sets `[approval] private_tracker_writes` to `batch` or `none`
(default `each`: the batch entry point refuses), a skill writes those writes into one JSON manifest in the workspace
(`{"version": 1, "ops": [{"op": …, "params": […]}, …]}`, 1–200 entries, positional parameters exactly as a single call takes them).
`vetted-op-read --caller <skill> batch-check <manifest>` checks it against the approved policy and prints one line per entry
(bodies by size and SHA-256 prefix, file titles by size; no content but a reporter-visible comment's first line) and a digest; it runs nothing.
The digest binds the destination and what runs: the approved policy's hash, tracker, tracker backend, board id, resolved workspace and mode,
the manifest, every body and title it names, and every entry's built command, so a manifest checked under one policy is refused under another.
`vetted-op-tracker-batch --caller <skill> --expect <digest> <manifest>` checks the manifest again,
refuses a digest that does not match, and runs the entries in order, stopping at the first failure.
A `gh` call that fails before its request was sent (gh's error names the connect phase, a name lookup, or a TLS handshake timeout) is retried up to four times with backoff;
any other failure, where the request may have landed, is never retried.
Its report lists the entries that `succeeded`, the failing one as `unknown` (a write can land and still exit non-zero), with `failed_before_request: true` when its first call never reached GitHub, and the rest as `not_run`;
the caller reads the tracker before proposing an unknown entry again.
Body and title files are consumed only after every entry succeeded.
After a stop the manifest is renamed `<name>.stopped-at-<N>.json` (same bytes, same digest) and the report's `resume` names it;
`--start-at <M>` resumes it from entry `M`, refused unless `M >= N`, and a run of it without `--start-at` is refused, so it is never rerun blindly.
`--expect` still has to match the whole manifest's digest. After a full run the manifest is removed.
`vetted-op-tracker-batch-unprompted` takes the same arguments and refuses, before it reads the manifest, any policy not set to `none`.
Every check runs before the first write, and one failure refuses the whole batch:
batching on, the schema, every operation in the closed `BATCHABLE` list of private-tracker writes or the closed `OUTBOUND_BATCHABLE` pair
(other public and outbound writes — `pr-*`, `repo-issue-*`, `cve-allocate`, `tracker-publish`, `vetted-op-git` — are refused by name, even when granted),
the caller's grants, the single-call parameter checks and builder, a built argv that addresses the tracker or the policy's board,
and, on GitHub, the forge reporting the tracker private and a touched board not public.
`OUTBOUND_BATCHABLE` is `advisory-comment`, whose argv must be exactly the comment `POST` on the policy's upstream repository,
and `cve-record-update`, whose argv must be exactly the vetted client command with `--no-promote-to-public` and no override flag,
and whose record may not carry `CNA_private.state` `PUBLIC` (refused before anything runs: a batch never moves a record to `PUBLIC`).
Their summary lines say where they write (the reporter-visible comment's first line, the record's id, PMC and state), every body shows its size and a SHA-256 prefix,
and a manifest holding either runs only on `vetted-op-tracker-batch`: `-unprompted` refuses it.
The prompt is the harness's: both batch dispatchers are excluded from the sandbox and on `ask` like the other write dispatchers.
sandbox-lint accepts `allow` for `vetted-op-tracker-batch-unprompted` alone, which an adopter writes only under `none`;
since that script runs no other mode, an `allow` for one project cannot run another approved project's `batch` policy unprompted, whichever policy `--policy-from` or `cd` selects.
`batch-check` and both batch dispatchers take `--policy-from <dir>` with the single-call dispatchers' confinement:
only a checkout the operator's own `operator-git.toml` lists, compared as text before the file system is touched,
and only an approved policy there that lists that checkout for its upstream; a repeated `--policy-from` is refused.
Design, alternatives and the trade-off of `none`:
[`docs/designs/2026-11-26-vetted-ops-batch-tracker-writes.md`](../../../docs/designs/2026-11-26-vetted-ops-batch-tracker-writes.md).

## Git operations the sandbox blocks (`vetted-op-git`)

A fourth entry point, `vetted-op-git`
(`tools/vetted-ops/src/vetted_ops/git_ops.py`, #2161), runs the git steps a
sandboxed session cannot: a push over SSH (the proxy gives no TCP and a
hardware key's touch prompt never reaches the user) and adding, moving or
removing a linked worktree the session did not create (its administrative
directory is read-only). It is excluded from the sandbox and kept on `ask`,
like `vetted-op`.
Operations are closed shapes: `git-push-branch` (a leased push, `--force-with-lease`
on the caller's expected SHA or `new`, to the policy's `fork` or to an
`upstream_push`-matching branch of upstream, protected branches always
refused, an emptied rebase refused), `git-delete-fork-branch` (a branch on the
policy's fork only, never a protected one, and only once the forge reports a
merged pull request against upstream headed by it at the caller's expected
SHA; leased on that SHA), `git-push-pr-head` (a maintainer fixup:
fast-forwards an open upstream pull request's head branch, named by the
caller so the confirmation shows it and checked against what the forge
reports, leased on the head the caller built on, at most ten non-merge
commits on top, apart from a merge of upstream's `pr_base` (fetched by the
operation), whose upstream commits do not count; a contributor's fork only
when its author allows maintainer edits), `git-merge-upstream` (a signed merge
of a full SHA of the upstream `pr_base`, fetched by the operation, into a clean
non-protected topic branch at the caller's expected SHA, with a fixed message;
when the user signs, the commits it vouches for must carry their signature:
on their own branch every commit not on upstream, on a pull request's branch
only those on top of the head the forge reports; a conflict aborts and names
the paths, and a merge onto a moved branch is refused and left for the user to check),
(`git-worktree-add`, `git-cherry-pick`, `git-rebase` and `git-merge-upstream` apply the same harness-file check, through the same code: a new worktree's start as for `git-worktree-sync`, the branch's own harness files on disk already or upstream's where it left `pr_base` for a pick or a merge, no picked or replayed commit changing a harness file, no harness file changed by both the branch and upstream in a merge, and the written entries verified after the command;
`git-worktree-add` and `git-backport-pick` also take harness files equal to those at the upstream tip of a `fast_forward_bases` branch that the commit is or reaches, the tip asked of the policy's URL during the call and verified through re-hashed objects, never a local ref (a harness file reaches such a tip through a reviewed pull request, or through `git-fast-forward-pr` as a verified pick of the same upstream change),
and `git-backport-pick` replays a verified upstream commit that changes a harness file when every harness path it changed ends up exactly as that commit has it, naming them, and goes back to the expected commit otherwise), `git-switch` (a clean working tree to an existing local branch, only when
the branch's own commits leave its files that steer the agent harness
(the paths listed in `HARNESS_PATHS`, not every file a harness may read),
editor task, run and MCP configurations included (`.vscode/tasks.json`,
`.vscode/mcp.json`, `.vscode/settings.json`, `.idea/runConfigurations`, `.cursor`, #2687),
plus the policy's `harness_paths`, as upstream's `pr_base` had them where
the branch left it: that commit asked of the policy's URL during the
call, both trees walked through objects re-hashed against their names,
and every harness file written hashed again after the checkout),
`git-switch-create` (a new, non-protected topic branch at upstream's
`pr_base` as the policy's URL reports it during the call, then `git-switch`
to it; a branch it could not switch to is deleted again),
`git-worktree-sync` (`reset --keep` of a
clean linked worktree, to a commit whose harness files are those of `HEAD` and on disk there, or upstream's where it left `pr_base`, as for `git-switch`; the main checkout only as a fast-forward of `pr_base` to a commit in upstream's history, naming a changed vetted-ops policy that now needs approving again), `git-rebase` (a clean, non-protected topic branch with no
merge commits onto a full SHA of the upstream `pr_base`, which the operation
fetches itself from the policy URL and checks against that fetch's own result;
refused unless the branch is at the caller's expected SHA, also at the instant it is moved,
or if another worktree has it checked out; `git rebase` never runs and no rebase state is read from the git directory:
each commit is merged (`git merge-tree`) and committed (`git commit-tree`) in the object store, keeping its author, date, encoding and message,
and the branch, the index and the files change once at the end, after the result's harness entries were verified; re-signs as `commit.gpgSign` reads in that
repository (its own value or a matching `includeIf` section, pinned on the
replaying command; a value git cannot read as a boolean refuses), and when that
signs commits, refuses any replayed commit without the user's good signature,
so a commit the agent made unsigned in the sandbox is never signed; a conflict names the
paths and changes nothing, #3511), `git-cherry-pick` (one plain commit onto a clean
non-protected topic branch at the caller's expected SHA, to finish a
conflicting rebase commit by commit; when the user signs, the commit must
already carry their signature; a conflict goes back to the commit checked before the start, never through
`--abort`, and a branch that moved meanwhile stays where it is, and a
pick onto a moved branch is refused and left for the user to check), `git-backport-pick` (one plain commit of
upstream's `pr_base` onto a clean non-protected topic branch at the caller's expected SHA, with `git cherry-pick -x`;
the commit is reached from the `pr_base` the operation fetches through parent links re-hashed against their names,
since the forge, not the user, signed it, and the new commit is signed per the user's configuration; a harness file
the commit changed lands only exactly as the commit has it, and on a `fast_forward_bases` line the branch's harness
files may be that line's upstream tip's; conflict and moved-branch handling are those of `git-cherry-pick`),
`git-fast-forward-pr` (fast-forwards the base of an
open upstream pull request to its head at the caller's expected SHA, only when the base matches the policy's
`[git] fast_forward_bases` (none by default), the base's tip is an ancestor of the head, the commits between them are
a linear series read through re-hashed objects, each signed by a key the user trusts (their keyring or allowed-signers
file), as `git-backport-pick` and `git-commit` sign them, so a user who does not sign commits is refused; no commit in
that range changes a path under `.github/workflows/` or `.github/actions/`, `.asf.yaml`, or a harness path, unless it is
a `-x` pick of a verified upstream `pr_base` commit making the very same change, since the required checks run the
head's own workflows and actions, and a harness file on the line's tip is later written outside the sandbox by
`git-worktree-add` and `git-backport-pick`; and every check the base requires, across
its rulesets and classic protection, succeeded on the head, so a base with no required check, a protection summary
that does not say whether the branch is protected, and a neutral or skipped check all refuse; the unpinned required
status `fast-forward-only`, which only holds the merge button, is neither waited for nor counted; pushed to the upstream
URL, never forced), `git-worktree-add` and
`git-worktree-remove`
(never `--force`; `git-worktree-remove-batch` removes up to 50 listed in a workspace file,
checking the whole list before removing any and keeping one with changes while the rest go), and the publishing steps (#2224): `git-stage` (exactly the
files listed in a workspace file, relative paths inside the worktree, never a
directory; each is read through the worktree's descriptor without following a
symlink, stored with `git hash-object` and entered in the index by object name;
an ignore rule does not refuse a tracked file, while a new ignored file and a
`.env` name the sandbox cannot read stay refused), `git-commit` (what is staged, on a non-protected branch, message from
a workspace file, signed as `commit.gpgSign` reads in that repository), `git-fetch` (one upstream
branch from the policy's URL into `refs/remotes/<upstream_remote>/<branch>`) and
`git-pr-create` (a pull request from `<fork>:<branch>` against `pr_base`, the
title on the command line so the confirmation shows it, the body from a
workspace file, both refused when they hold a never-publish term from
`forbidden_terms.py`, except the ones the policy's `[git] published_terms`
names: only `CVE id` and `CVE`, a project key the operator file cannot set, for
the policy of a site repository whose pull requests add records already public;
it requires `[git] published_paths`, relative glob-free path prefixes, and
applies only when the forge's compare of the pushed branch against `pr_base`
lists every changed file under one of them, with the branch's head at the local
branch's commit, so a source-repository change never gets it; when the policy's
upstream is the framework repository itself, `apache/magpie`, the exact framework
names in `FRAMEWORK_IDENTIFIERS` are cut out before the scan and the bare word
`CVE` / `CVEs` (`FRAMEWORK_ALLOWED_TERMS`) is not reported, while a CVE id and
security-fix framing are still matched on the text as written and every other
term is still refused).
`--policy-from <absolute dir>` (on `vetted-op-git`, and on `vetted-op`,
`vetted-op-read` and `vetted-op-tracker`, where it makes even a read require an
approved policy; on all of them the directory must be a `checkouts` entry of
the operator's `operator-git.toml`, checked before the file system is touched,
and the policy's upstream table must list it, so the unprompted read dispatcher
cannot probe the host; `approval-status`, `source` and `host-probes` refuse it) discovers the
policy from that directory instead of the working directory; only an approved policy acts either way, so it lets a
tracker session reach a site repository's own policy without a `cd` that would
put the call back in the sandbox. `security-issue-sync` uses it to publish its
records pull request, granted only in a policy whose `[repos] upstream` is the
site repository (the README's second-policy example).
`[git]` values bound them: the project's (`upstream_push`, `fast_forward_bases`, `protected`,
`pr_base`, `host`) from the policy's `[git]` table, and each operator's
(`checkouts`, `fork`, `worktree_roots`, `upstream_remote`, `transport`, more
`protected`) from `~/.config/apache-magpie/vetted-ops/operator-git.toml`, one
table per upstream repository, which may not set a project key (#2227). A worktree
root must be owned by the operator and writable by nobody else.
When that table is missing, the refusal prints a ready-to-save draft of it
(main checkout, upstream remote, a `<checkout>-worktrees` root, the fork left as
a placeholder), and under the secure setup `setup config` Step 3a.3 proposes the
same table as a line the user runs, never writing the file itself (#2230).
Safety rests on: destinations built from policy, never from a configured
remote; refusal while repository config holds any key outside an inert list,
checked in every working tree and again before the acting command (the list
admits `gh-stack.remote`, which `gh stack link` writes and git never reads,
#2263, and `lfs.repositoryformatversion` and, for an `http(s)` endpoint,
`lfs.<url>/info/lfs.access` and `lfs.<url>/info/lfs.locksverify`, which Git
LFS writes into any repository its commands or hooks run in and only Git LFS,
never run here, reads); the signing and verification settings (`gpg.format`, the gpg programs,
the allowed-signers and revocation files, the default-key command, the minimum
trust level, `user.signingKey`) pinned to the user's own values on every call
(#2282), read for the validated repository from system and global scope only,
so a signer set in a matching `includeIf` section is kept (#2716);
refusal of a repository with `.git/info/grafts`, `.git/shallow`, `.git/objects/info/alternates`
(an empty regular file excepted: it names no store)
or a link git could write through in its git directory, the main one and a
linked worktree's own (a symbolic or hard link at its top, a symbolic link
under the directories git writes into, or a hard-linked reflog),
checked last in the configuration check (#2687);
refusal while changes git set aside for an unfinished merge are pending, or
while a harness file marked assume-unchanged or skip-worktree differs on disk;
refusal of a repository with `.git/info/attributes`, which git reads even with
the working tree's attributes off, and, when the user's configuration defines
any filter driver, one with an empty name included (#3512), of a `.lfsconfig` in any letter case in the working tree,
the index, `HEAD` or a commit the operation checks out, since Git LFS takes its
server from it (`git-worktree-add` refuses a start commit holding one whatever
the configuration) (#2716); pinned
config (no fsmonitor/gc, `https`/`ssh` only, attributes read from the empty
tree, hooks never run, `--no-verify`, `rerere` off, no autostash applied, every configured filter driver switched
off on each call, no submodule recursion, no lazy fetch); refusal of a Git LFS
repository (a non-empty `lfs/objects` store, not an empty one or the
`lfs/tmp` and `lfs/cache` Git LFS leaves wherever its commands or hooks run, or `filter=lfs` in a
`.gitattributes` of the index, `HEAD` or a commit checked out); validated directories held by
descriptor and git given the validated git directory; and every `GIT_*`
variable dropped with `HOME` taken from the password database
(`Path.home()` on Windows, where the workspace's POSIX owner and mode checks
are skipped; #2678, #2684).
Git 2.42 or newer is required.
The `pre-push` checks run in the sandbox first. The pre-commit checks are
enforced: `vetted-op-checks`, the one vetted-ops command that runs inside the
sandbox (no exclusion names it, and a test keeps it so), starts from the
readable per-version copy the plugin's session hook keeps at
`~/.cache/apache-magpie/vetted-ops/current` (the sandbox cannot read
`~/.claude/magpie/`), runs the worktree's
hooks on the listed paths and records the content they passed in
`<workspace>/checks/` (in a linked worktree whose git directory the sandbox
cannot read, it computes SHA-1 blob ids itself and refuses when a hook
configuration is present, since the hook manager runs git, unless the
policy is a records-site one with `[git] site_hooks = "skip"`, where
`--skip-site-hooks` records them as skipped and `git-commit` accepts only
that policy's record); `git-commit` refuses a staged path missing from that
record or staged with other content. The record is sandbox-writable, so it
holds an agent to the checks the way CI does, not against a forgery.

**Publishing skills run these steps through one shared block** (#2228).
`tools/dev/blocks/vetted-git-publish.md`, rendered with each skill's `--caller`
into a `vetted-git-publish.md` companion, takes a change to an open pull request
(fetch, worktree, checks, stage, commit, push, open, label, then rebase,
cherry-pick, worktree sync or removal and fork-branch cleanup as needed) for
`security-issue-fix`, `issue-fix-workflow`, `audit-finding-fix`,
`setup-upstream-fix`, `setup-override-upstream`, `pr-management-shepherd`,
`pr-management-code-review` (fixups), `release-audit-report`, `release-prepare`,
`release-announce-draft`, `security-submit-to-oss-scan` and
`committer-onboarding`.
With no `[git]` values configured it hands the user the commands instead; a
draft pull request or a base other than `pr_base` keeps `gh pr create --web`.
Labelling uses the existing `pr-add-label`, with labels listed by name in
`[values]`, never a pattern (#2283); `security-issue-fix` labels its public pull
request only after `<sm> scrub` passes the labels too (#2304).
`tests/test_publish_grants.py` fails when the block names an operation that a
carrying skill is not granted, in the README `[callers]` example or in Magpie's
own policy (draft-PR flows get no `git-pr-create` or `pr-add-label`), and
`tests/test_committed_policy.py` fails when the committed policy is invalid TOML,
grants an operation that does not exist, or misses a taxonomy label from
`docs/labels-and-capabilities.md` (#2231, #2283).
Magpie's own policy grants the installed non-security skills the callers the
README example lists; the security-family callers are left out because the
framework checkout has no tracker (#2320).

**Keeping a policy's grants current** (#2235, #2299).
`setup` reconcile check 3a compares every caller the policy declares, and every
installed skill the README `[callers]` example names, with that example and
reports missing operations as a minimal TOML diff for the user to save; it never
proposes removing a grant.
For callers an approved policy declares it takes the missing list from
`vetted-op-grant plan --json` and proposes the one `vetted-op-grant add` command
instead, which `setup-upgrade` runs as a plan item behind its prompt.
For a caller that opens and labels pull requests it also lists the upstream's
`<dimension>:<value>` labels and proposes them by name in `[values]
upstream_labels`, grouped by prefix.
`setup verify` check 11 runs it read-only, the isolated-setup install (Step V)
and update (a fifth drift check) run it too, and `vetted-op-read
approval-status` (no options, so it cannot probe other files) prints whether
the discovered policy is approved, for verify check 11a and for the
re-approval line `upgrade` hands the user.
`vetted-op-read host-probes` (no options either) reads the secure-setup facts
the sandbox hides and prints derived facts, never a file's content: the
`agent-iso.sh` source lines of `~/.bashrc` / `~/.zshrc`, the `cache-dir` of
`~/.config/uv/uv.toml`, whether `~/.config/apache-magpie/agent-iso.sh` matches
the plugin's copy, and whether each comdev MCP checkout registered in
`~/.claude.json` is at `apache/comdev` `main` (`git ls-remote`, never a fetch,
hooks and fsmonitor off). `upgrade`, `isolated-setup-update` and
`isolated-setup-verify` run it instead of handing the user those commands, and
`isolated_verify check --host-probes <file>` decides checks 4 and 19b from it.
The example grants only what a skill runs: the unused OSV grants for
`security-issue-triage` and `security-issue-deduplicate` were dropped, with a
test that every OSV grant those callers hold is named in the skill (#2250).

**A value the policy does not list** (#2404).
The dispatchers' exit codes are `0` ok, `2` usage, `3` refused, `4` the command failed, and `5` an unlisted value:
a plain-name value of an enum-gated parameter that its `[values]` list (and, for milestones and upstream labels, its `_patterns`) does not admit.
An upstream label is also admitted, with `upstream_labels_from_repo = true`, when the upstream repository already defines it (read live with `upstream-label-list` only when the list and patterns did not decide; an unreadable list admits nothing).
Neither a pattern nor the repository's list admits a guarded label to a write: `upstream_labels_guarded` patterns, by default `ci` and `test` as words and `merg`, `release`/`releasing`, `backport`, `deploy` anywhere, mark the labels that start CI, merge, release or deploy, and only an exact `upstream_labels` entry admits one (`tests/test_upstream_labels.py`).
Exit `5` prints the human refusal line and then one JSON object line per value on stderr
(`refused: "unlisted-value"`, `operation`, `caller`, `parameter`, `value`, `key`, `policy`, `approved_copy`, plus `entry` in a batch),
on every entry point, reads, dry runs and both batch scripts included, before anything runs;
on a non-GitHub tracker the check precedes the translation.
`issue-create-labeled` reports every unlisted label of its array, and a batch every unlisted value of its manifest.
Everything else keeps exit `3` with no JSON line: an unknown operation, a caller not granted it,
a malformed value (an unlisted value that is not a plain name included), and a policy with no list for the key at all.
The allowlist is unchanged; skills recover through the shared `unlisted-value-ask` block,
which asks the user to add the value permanently (a minimal diff the user applies and re-approves; the agent never writes the policy or its approved copy) or to skip that one write.
Before offering to add a value the block checks it exists with a read the caller is granted:
`label-list`, `milestone-list` or `collaborators` on the tracker, and `upstream-label-list` (the upstream repository's labels, at most 200) for an `upstream_labels` value;
the README example and `test_publish_grants.py` grant `upstream-label-list` to every caller that holds `pr-add-label` (#2491).
`tests/test_unlisted_value.py` pins the shape for every enum-gated operation.

Every install method provides the stable path the dispatchers start from,
`~/.claude/magpie/vetted-ops`. A marketplace install links it into the
plugin cache (the plugin's session hook keeps it current). A pinned snapshot
gets a real copy of `<snapshot-dir>/tools/vetted-ops`, made by `setup` and
refreshed by `setup update`, both as lines the user runs. A framework
checkout links it into the main checkout's own `tools/`, so a vetted-ops
change is what the next call runs; that code is the agent's to edit, so
agent-guard's `vetted-ops-source` check answers `ask` for every launch through
such a link, `vetted-op-read` included; a harness whose hook cannot ask (Codex
and the other deny-only adapters) refuses it instead, unless
`MAGPIE_ALLOW_VETTED_PATH=1` (#2287, #2297). The plugin's hook moves only a link
into its own cache, never a copy or a checkout link, and
`vetted-op-read source` reports which of the three is in use (`setup verify`
check 11b).

Nothing in the sandbox stops a plain branch-moving `git` command before it half-applies,
so agent-guard's `vetted-git-redirect` check answers `ask` for a `git rebase`, `git merge`, `git pull`,
`git switch` or `git checkout <branch>` / `-b` that Claude Code would run sandboxed
(sandbox enabled in its settings, no allowed `dangerouslyDisableSandbox`, no `excludedCommands` match)
in a repository whose policy is approved (discovered through `policy_source` and matched byte for byte against an approved copy)
and configures git operations (a `[git]` table, or the operator's table for its upstream);
an unapproved policy makes the vetted operations refuse too, so it is not asked about.
The question names the `vetted-op-git` operation, its parameters and the `~` launch:
the harness files the sandbox keeps read-only make the plain command fail half-way when the new commit changes one,
leaving the working tree on the new commit and HEAD and the index on the old.
File restores, `--abort` / `--continue` of a rebase or merge under way and other `git` commands are not asked about;
the deny-only adapters let it through, and `MAGPIE_ALLOW_SANDBOXED_GIT=1` skips it.

## Running git outside the sandbox

Any framework code that runs `git` outside the sandbox (`vetted-op-git`, the local tracker's backend, an export for a review) follows the same rules,
because a repository's configuration and files can otherwise make git start a program:

- Pin every setting that starts a program (`core.fsmonitor`, hooks, `core.sshCommand`, the allowed transports, and so on) on each call, so the repository's own configuration cannot replace it.
- Switch off every configured filter driver through `GIT_CONFIG_*` (empty `clean`, `smudge` and `process`, `required` false), reading the configured drivers again on each call.
- Set `GIT_ATTR_SOURCE` to the empty tree, so the working tree's attributes assign no filter, and `GIT_NO_LAZY_FETCH=1`, so a partial clone fetches nothing.
- Set `submodule.recurse=false`, and pass `--ignore-submodules` to `status`, so git never runs inside a submodule.
- Accept only a real `.git` directory, or a `.git` file whose `gitdir:` line names one.
- Fail closed: when the configuration cannot be read, refuse rather than run git without the pins.
- Test the filter pins with an edit that keeps the file's size, which makes git read the file and so run a clean filter, rather than one that changes the size, which git notices without running it.

## Every harness

`docs/adapters/harnesses/vetted-operations.md` makes vetted-ops the default
route for forge, tracker, workflow and publication actions in every harness,
interactive, headless, CI or server-side (#2650): reads go through
`vetted-op-read`, confirmed tracker or workflow writes through `vetted-op`,
publication and branch repair through `vetted-op-git`, and batch tracker
writes through `vetted-op-tracker-batch` (or its unprompted variant only
where the skill permits it). A raw `gh`, `curl` or `git push` never replaces a
catalogue operation. A refusal (no fixed-shape operation, or a missing caller
grant) stops the harness, which reports the operation, parameters, caller and
reason; the fix is the smallest reviewed catalogue or caller-policy entry.
Native harness approval is an additional layer, not a replacement. Every
harness page links to it.

The `cloud-cli` guard rejects direct `aws`, `gcloud`, `az`, `gsutil` and `bq` invocations, and `aws-vault exec` (#2893).
Cloud reads use the installed `vetted-op-cloud` dispatcher alone with the current checkout's approved policy.
The guard refuses directory and policy overrides.
`vetted-op-cloud` runs a per-provider session check (`SESSION_CHECKS`) after the CLI is found and before the operation (#2928).
The check uses fixed CLI reads and file metadata only, never prints a credential, and refuses with the login command for the maintainer's terminal.

- AWS: the dedicated credentials file is absent or empty, `aws configure list` shows `sso`, and `sts get-caller-identity` names the policy's account through an `AWSReservedSSO_` role.
- Google Cloud: an active non-service account, and no `auth/credential_file_override` or `auth/access_token_file`.
- Azure: no service-principal entry in the dedicated folder, and an account of type `user`.

Each cloud CLI starts in `/`, never in the caller's folder, so a call does not depend on where it is made, and `az` also gets `PYTHONSAFEPATH=1`; a version manager's shim therefore needs its version pinned at home level (#3567).

A failed operation also prints the login command.

`vetted-op-cloud batch` runs a plan of catalogue reads for one provider and scope in one call (#3440).
It checks every entry as it checks a single call before anything runs, and the first invalid entry refuses the whole plan.
It saves the filtered outputs and the failures to one file in the vetted-ops workspace and prints none of them.

The catalogue's audit-logging reads serve the cloud audit-log measures, each scoped to the policy's account, project or subscription:
CloudTrail trails, trail status and event selectors on AWS, where only a trail may be named by name instead of ARN, so no other parameter can skip the account check;
log sinks, log buckets, exclusions and the IAM bindings and audit configs of the project and its folders and organization on Google Cloud;
subscription and resource diagnostic settings, storage account properties and container immutability policies on Azure.
Storage reads accept only the buckets and storage accounts the policy lists; `az-storage-account-show` returns the whole account object, network rules included, but no access keys.
`vetted-op-cloud list-ops` and the [vetted-ops README](../../vetted-ops/README.md#cloud-reads-through-vetted-op-cloud) list the operations.

## Codex native integration

The Codex marketplace advertises the self-contained vetted-ops substrate plugin.
Its packaged runtime and policy remain separate: fixed code lives outside
workspace-writable roots, while the adopter supplies the existing policy.
The shared SessionStart stable-path hook requires Codex hook-definition trust.

`vetted-ops-codex-rules` only prints native rules for review and installation in
user scope, with absolute stable paths rather than version globs, never `~`
(execpolicy rejects `~` words, and a `~` rule would follow a reassignable `HOME`
or a relative `~` directory). `--hook` prints a Codex-only PreToolUse hook that
rewrites a command that is exactly one `vetted-op-read` call in the `~` spelling
to the absolute path fixed at render time, before the rules evaluate it.
The hook leaves cloud reads, writes and compound commands untouched.
The launcher rules allow only `vetted-op-read` and `vetted-op-label` and prompt for the other dispatchers,
including `vetted-op-cloud`. There is no general uv allowance or automatic policy edit.
Codex escalation and native rules replace Claude's sandbox exclusions.

Source changes to runtime code, hooks, metadata or README trigger the packaging
consistency hook in diff-scoped PR CI as well as whole-tree runs.
Packaged README links to shipped files stay local; links to framework files
outside the installed package point to their public source.

## Deterministic collaborator-trust tagging on reads

Read-only `gh` operations that return authored GitHub JSON (`issue-view`,
`issue-comments`, `pr-view`, `pr-view-with-body`, `pr-comments`, `pr-reviews`)
are annotated in `vetted-op-read` with a `magpie_trust` object
(`{"collaborator": bool, "roster_complete": bool}`) on single-object payloads,
list elements, and nested `comments` entries (#2661). The collaborator roster is
fetched from the policy's tracker or upstream repository through the same lookup
helper that tracker procedures use; missing repositories or collaborator-API
failures fail closed (`collaborator: false`, `roster_complete: false`), and
empty or non-JSON outputs pass through unchanged.

## Non-goals

- **Replacing the sandbox.** This operates at Layer 3 only. Layers 0–2 are
  unchanged and still carry the load.
- **Removing human confirmation from genuinely novel actions.** Anything outside
  the catalogue keeps its `ask` rule. The catalogue is deliberately small and
  grows by review.
- **Pretending `--caller` is authentication.** Stated plainly wherever the
  mechanism is documented.
