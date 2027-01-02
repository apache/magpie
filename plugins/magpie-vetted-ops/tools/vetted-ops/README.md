<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [vetted-ops](#vetted-ops)
  - [Prerequisites](#prerequisites)
  - [Why](#why)
  - [What it actually guarantees](#what-it-actually-guarantees)
    - [The boundary is the entry point, not `--caller`](#the-boundary-is-the-entry-point-not---caller)
  - [Configuration](#configuration)
  - [CLI](#cli)
    - [A value the policy does not list](#a-value-the-policy-does-not-list)
    - [The label dispatcher](#the-label-dispatcher)
    - [Where do the dispatchers start from?](#where-do-the-dispatchers-start-from)
    - [The protected uv cache](#the-protected-uv-cache)
    - [Is the policy approved?](#is-the-policy-approved)
    - [What the sandbox hides: host-probes](#what-the-sandbox-hides-host-probes)
    - [Adding the framework's grants in one step](#adding-the-frameworks-grants-in-one-step)
    - [One resolution, also used by the guard](#one-resolution-also-used-by-the-guard)
    - [Saving a read instead of printing it](#saving-a-read-instead-of-printing-it)
    - [Searching the upstream repository](#searching-the-upstream-repository)
    - [Scanning the tracker for identifiers and replies](#scanning-the-tracker-for-identifiers-and-replies)
    - [The Vulnogram CVE-tool operations](#the-vulnogram-cve-tool-operations)
    - [The project board](#the-project-board)
    - [The pr-management-triage reads](#the-pr-management-triage-reads)
    - [The other pr-management reads](#the-other-pr-management-reads)
    - [The issue-board-sync reads](#the-issue-board-sync-reads)
    - [The pr-management-stats reads](#the-pr-management-stats-reads)
  - [Repository settings](#repository-settings)
    - [Release branches and the ASF actions allowlist](#release-branches-and-the-asf-actions-allowlist)
  - [Tracker procedures: rollup and body-field writes](#tracker-procedures-rollup-and-body-field-writes)
  - [Report pages on the tracker's wiki](#report-pages-on-the-trackers-wiki)
  - [Release-plan pages on the tracker's wiki](#release-plan-pages-on-the-trackers-wiki)
  - [Release plans in a public planning issue](#release-plans-in-a-public-planning-issue)
  - [Batches of private-tracker writes](#batches-of-private-tracker-writes)
  - [Tracker backends](#tracker-backends)
  - [Git operations the sandbox blocks](#git-operations-the-sandbox-blocks)
  - [Cloud reads through `vetted-op-cloud`](#cloud-reads-through-vetted-op-cloud)
    - [A plan of reads: `batch`](#a-plan-of-reads-batch)
  - [Wiring it into settings](#wiring-it-into-settings)
    - [Codex native rules](#codex-native-rules)
  - [Tests](#tests)
  - [Referenced by](#referenced-by)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# vetted-ops

**Capability:** substrate:sandbox

**Harness:** agnostic

A dispatcher for **fixed, policy-scoped forge operations**, so an agent session
needs *one* allowlist entry instead of a dozen wildcard `ask` rules.

## Prerequisites

- **Runtime:** Python 3.14+ via `uv`.
The package itself is stdlib-only.
- **CLIs:** the `gh` CLI on `PATH`, authenticated for the repositories the policy names.
HTTP operations do not use `gh` or `curl`; they use the `urllib.request` standard library module.
With a non-GitHub security tracker (`[tracker] platform`), tracker operations run `uv` and that backend's CLI instead of `gh` — see [Tracker backends](#tracker-backends).
`vetted-op-cloud` runs `aws`, `gcloud` or `az` instead, each only for the providers its policy configures (see [Cloud reads through `vetted-op-cloud`](#cloud-reads-through-vetted-op-cloud)).
The public `discussions-*` reads run `uv` and the [Discussions adapter](../mail-archive-github-discussions/README.md#sandboxed-reads) shipped beside this dispatcher.
- **Credentials:** whatever `gh` already uses (`~/.config/gh/`).
This tool reads no credential of its own and stores none.
- **Network:** `github.com` / `api.github.com` for `gh` operations.
HTTP operations connect to the domains configured in the `[endpoints]` table (e.g., `api.osv.dev`, `cveawg.mitre.org`).
- **Configuration:** a policy TOML (see *Configuration*).
Without one, every operation refuses.

## Why

[RFC-AI-0002 Layer 3](https://github.com/apache/magpie/blob/main/docs/rfcs/RFC-AI-0002.md) forces confirmation on every
outward-visible action:

```json
"ask": [ "Bash(gh issue edit *)", "Bash(gh issue comment *)",
         "Bash(gh issue close *)", "Bash(gh api * -X *)", … ]
```

The wildcard is doing the work, and it is also the cost. `gh issue edit *` covers
an unbounded argument surface — `--add-label`, `--body`, `--repo <somewhere
else>` — so a human has to read every invocation to know what it does. On a
sweep that touches thirty trackers, that is a hundred prompts, and the hundredth
gets the same attention as the first. Prompt fatigue is itself a security
problem.

This tool removes the wildcard rather than the confirmation. Each operation is a
**closed shape**: a name, typed parameters, and a builder that returns an argv
list. The repository comes from policy, not the command line. Labels, milestones,
assignees, board columns and close reasons must be values the policy declares.
Because the effect set is bounded by construction, the dispatcher can be
`allow`ed once instead of `ask`ed every time.

## What it actually guarantees

Being precise, because a security tool that overstates itself is worse than none:

- **A parameter can never become a command.** Builders return `list[str]`, executed
  with `subprocess.run(..., shell=False)`. There is no string interpolation
  anywhere in the path, so `1; rm -rf /` is simply an invalid issue number.
- **A parameter can never become a flag.** Any parameter starting with `-` is
  refused before validation, which closes flag-injection into `gh`.
- **The repo is not addressable.** No operation takes a repository parameter; it
  is read from policy. An operation cannot be pointed at another repository, and
  parameters that reach an API *path* — repo paths and git refs — refuse `..`,
  so none of them can walk out of the pinned repository either.
- **Body content is free; body *location* and *timing* are not.** Comment bodies
  may contain anything — backticks, `$(…)`, newlines — because content is never
  interpolated into a command. What is constrained is which file may be read and
  when. The file must resolve inside the configured workspace, that workspace
  must be owned by you and closed to group and world, and a symlink is refused
  (`O_NOFOLLOW`, plus a realpath check for the parents). The dispatcher then
  **reads the bytes itself and pipes them to `gh` on stdin**, so there is exactly
  one open. Handing `gh` a path would leave a window between the check and the
  send in which the file could be swapped; the bytes that were validated are the
  bytes that get published.
- **Published files do not stay behind.** Once a write succeeds, the dispatcher
  deletes the body and title files it read, when each is still a regular file
  inside the workspace. The workspace outlives the session, and these files often
  carry text from a private report. A failed write or a `--dry-run` keeps them,
  so the call can be retried; a file a skill needs again is kept elsewhere.
- **Writes cannot be reached through the read entry point.** `vetted-op-read`
  refuses any operation with `writes=True` *before* it consults the policy or
  looks at `--caller`, so the refusal cannot be argued out of it by argv. This
  is the one property that makes an unattended `allow` defensible — see below.
- **GraphQL is named, not written.** `gh api graphql` normally takes a query as a
  string — the widest surface `gh` offers. Here a caller names one of the
  documents shipped in [`queries/`](src/vetted_ops/queries), the dispatcher
  supplies the text, and `owner`/`name` come from policy. A caller can choose
  among the allowlisted queries; it cannot write one, and cannot re-aim one at
  another repository.
- **A parameter can never become a URL path traversal.**
For HTTP operations, URLs are built from closed templates and injected parameters are strictly validated to refuse `..` and shell characters.
A repository path (`path`, as in `repo-file`) is `/`-separated names: a name may start with a dot (`.github/CODEOWNERS`), and an empty, `.` or `..` segment is refused.
- **HTTP operations are read-only by construction.**
The backend `"http-read"` implies `writes=False`, enforced by the dispatcher.
- **No `curl` or `wget` is involved.**
The `urllib.request` implementation automatically obeys `HTTP_PROXY` and `HTTPS_PROXY` environment variables (egress gateway).
- **HTTP responses are streamed to stdout**, or, with `--save`, written to one
file in a `saved/` directory you marked for it, and nowhere else (see
[Saving a read instead of printing it](#saving-a-read-instead-of-printing-it)).
- **Read-modify-write procedures stay on the tracker.**
The `procedure` backend (see [Tracker procedures](#tracker-procedures-rollup-and-body-field-writes)) runs a fixed sequence of `gh` calls, and every call passes a runner check first: `gh` only, no shell, `gh issue view|comment|edit` only with `--repo <tracker>`, `gh api` only under `repos/<tracker>/`, no `-F key=@<file>` or `--body-file <path>` (bodies travel on stdin), and no write at all from an operation declared read-only.
- **The catalogue is closed.**
Widening the surface means editing [`ops.py`](src/vetted_ops/ops.py) — a reviewed code change, not a runtime decision.

### The boundary is the entry point, not `--caller`

**Per-caller scoping is least-privilege, not a security boundary.** The policy
declares which operations each caller may run, and `--caller` is required. But
within one agent session the agent is a single principal that chooses what to
pass as `--caller`. This protects against *the wrong skill reaching for the wrong
operation* — a real and common failure, especially under prompt injection, where
a hostile issue body talks a read-only triage pass into closing something. It
does **not** stop a determined agent, and a permission rule must never be
written as though it does. Concretely: allowlisting `vetted-op *` on the strength
of a read-only caller name grants **every** operation in the catalogue, because
the next invocation can name a different caller.

Under Claude Code and Codex, agent-guard's `vetted-ops-caller` rule reads the session transcript and refuses a `--caller` that no running skill names in its own files.
In Claude Code the running skills are those invoked in the session back to the last slash command that starts one; in Codex they are the skills of the newest explicit skill prompt, the injected `<skill>` instruction message, and a skill the model selects implicitly is not seen.
The agent chooses its own skill invocation, so the rule catches an accidental caller swap, not a deliberate one: the per-caller split is still not an authorisation boundary.
It allows whenever it cannot tell which skill is running, and other harnesses do not enforce per-caller scoping, so the policy still limits the agent as a whole and the rest of this section stands.

What *can* be bound is the **entry point**, because a permission rule keys on the
command and argv cannot change which binary is running. The entry points have distinct permissions:

| Entry point | Can write? | Intended permission |
|---|---|---|
| `vetted-op-read` | never — refused before policy is consulted | `allow` |
| `vetted-op-tracker` | only the [tracker procedures](#tracker-procedures-rollup-and-body-field-writes), `tracker-publish`, [`wiki-page-put`](#report-pages-on-the-trackers-wiki) and [`release-plan-put`](#release-plan-pages-on-the-trackers-wiki) — everything else refused before policy is consulted | `ask`, and excluded from the sandbox |
| `vetted-op-git` | only the [git operations](#git-operations-the-sandbox-blocks), plus `git-pr-create` (the one `gh` call there) | `ask`, and excluded from the sandbox |
| `vetted-op-cloud` | never, only [cloud reads](#cloud-reads-through-vetted-op-cloud) | `ask`, and excluded from the sandbox |
| `vetted-op` | yes, subject to policy | `ask` (or unlisted) |

That split is what lets the read path lose its prompts without the write path
losing its gate, and it is why `--caller` repeated twice is an error rather than
a last-wins convenience: argparse keeps the last occurrence, so repetition would
let a command match a rule written against a read-only prefix while resolving to
a privileged caller.
Every dispatcher also refuses abbreviated long options (`--call` for `--caller`),
so each option is matched exactly, as that check and the permission rules assume.

For writes, the confirmation the harness puts in front of `vetted-op` is still
doing the work. A finer boundary — per-skill scope bound by the runtime — needs
something no portable mechanism offers yet: plugin manifests cannot declare
permissions, and `permissionMode` is unsupported for plugin-shipped agents. The
closest primitive is a subagent with a restricted `tools` list, which is **Claude
Code-specific**. See
[`tools/spec-loop/specs/vetted-command-surface.md`](https://github.com/apache/magpie/blob/main/tools/spec-loop/specs/vetted-command-surface.md)
for that trajectory.

**The policy file is only as protected as the filesystem makes it.** Rewriting
the policy cannot reach a write through `vetted-op-read` — that refusal ignores
the config entirely — but it can widen which repository the *reads* point at. If
the policy lives somewhere the agent's shell can write, treat its contents as
advisory rather than enforced.

**This is not a substitute for the sandbox.** It reduces prompt volume at Layer 3.
Layers 0–2 are unchanged and still carry the load.

**The uv cache is kept out of the sandbox's reach.** A plain `uv run`/`uvx` and the tools it starts would reuse `~/.cache/uv`, which the sandbox can write.
Every dispatcher therefore starts through the `vetted-op` launcher, which uses [a protected uv cache](#the-protected-uv-cache) instead ([design](https://github.com/apache/magpie/blob/main/docs/designs/2026-12-08-vetted-ops-uv-cache.md)).

## Configuration

> **Upgrade Note:** Existing adopters upgrading to use `osv-query-package`, `ghsa-list-package` or `ghsa-query-packages` must add `ecosystems = ["PyPI", "Maven", "npm", ...]` to the `[values]` table in their policy TOML; without it, `vetted-op-read` refuses package queries during parameter validation.
> Both GHSA package operations also require a final `advisory_type` argument.
> Check a package with separate `reviewed` and `malware` requests.

Adopter-owned, at
`.apache-magpie-overrides/tools/vetted-ops/config.toml` by default:

```toml
# Body files must resolve inside this directory.
workspace = "/tmp/agent-scratch"

[endpoints]
osv_api = "https://api.osv.dev/v1"
cve_services_api = "https://cveawg.mitre.org/api"

[repos]
tracker  = "acme/tracker"   # optional — see below
upstream = "acme/product"

[values]
labels        = ["needs triage", "security issue", "cve allocated", "pr merged",
                 "invalid", "defense-in-depth", "wontfix", "info-only"]
# Issues *and* PRs. List every label a skill may set, by name: a publishing
# skill labels the pull request it opened with pr-add-label, one per call.
# `security-issue-invalidate` adds `invalid`, `defense-in-depth`, `wontfix`
# and `info-only` by default, and removes the tracker's scope labels, so an
# adopter also lists its scope labels and any `invalidate.reason_labels` here.
# `pr-management-triage` adds three of these by name: mark-ready and
# promote-bot-draft add "ready for maintainer review", flag-suspicious
# "suspicious changes detected", and close the multiple-violations one.
upstream_labels = ["ready for maintainer review", "area:scheduler",
                   "suspicious changes detected",
                   "closed because of multiple quality violations"]
milestones    = ["1.2.3", "1.3.0"]
# Optional: full-match patterns that widen the list above (see below).
milestones_patterns = ['Providers \d{4}-\d{2}-\d{2}']
assignees     = ["alice", "bob"]
issue_states  = ["open", "closed", "all"]
pr_states     = ["open", "closed", "merged", "all"]
close_reasons = ["completed", "not planned"]
ecosystems    = ["PyPI", "Maven", "npm", "Go"]
# The PMC(s) whose Vulnogram tokens this project may use: a session can then never use another PMC's stored token.
pmcs          = ["<pmc>"]

board_project_id      = "PVT_kwDO…"   # ProjectV2 node id
board_status_field_id = "PVTSSF_…"    # its Status field id

[values.board_columns]           # column name -> single-select option id
"Assessed"      = "aee65beb"
"CVE allocated" = "aae2beb3"

# Optional: Product and Area fields (see "The project board"). Leave a
# field's pair out to keep it off; the default board has neither.
# board_area_field_id    = "PVTSSF_…"   # its Area field id
# board_product_field_id = "PVTSSF_…"   # its Product field id
# [values.board_areas]                  # area name -> single-select option id
# "Sandbox" = "5f1c2a9e"
# [values.board_products]               # product name -> single-select option id
# "Acme Product" = "8d0e4b17"

[callers]                        # caller -> operations it may run; callers are not authenticated, so the policy limits the agent as a whole
"security-issue-sync"   = ["issue-view", "issue-comments", "issue-add-label",
                           # Step 5: the saved issue and roster the generator reads,
                           # and the body it writes back.
                           "collaborators", "issue-edit-body",
                           "issue-set-milestone", "issue-comment", "comment-update",
                           "rollup-append", "rollup-amend-latest", "rollup-fold",
                           "body-field-get", "body-field-set",
                           "cve-check-published",
                           "advisory-view", "advisory-comments", "advisory-comment",
                           "issue-create-labeled",
                           "cve-record-fetch", "cve-record-update",
                           "board-item", "board-items", "board-add-item", "board-set-status",
                           "board-archive-item",
                           # Only with the Product / Area fields (their field ids set).
                           "board-set-area", "board-set-product", "board-clear-field",
                           # Advisory close-out: close the announced tracker and, when
                           # it was the last open one, its milestone.
                           "issue-close", "milestone-close",
                           # Step 1b: upstream PRs that mention the tracker, and the
                           # fixing PR's state and milestone.
                           "repo-pr-search", "pr-view",
                           # Before `fix released`: whether the fix is on the release branch.
                           "repo-file",
                           # The release-plan store: the plan's release manager and
                           # cut date, and the tracker added to it (a confirmed write);
                           # with the upstream-issue backend, the public planning
                           # issue's fields (a read only).
                           "release-plan-get", "release-plan-put", "release-plan-issue-get",
                           # A tracker joining another's CVE: the ledger issue that records its unused ID.
                           "issue-list-label"]
"security-cve-allocate" = ["issue-view", "issue-add-label", "comment-update",
                           "collaborators", "issue-edit-body", "issue-edit-title",
                           "rollup-append", "rollup-amend-latest", "rollup-fold",
                           "body-field-get", "body-field-set",
                           "cve-record-fetch", "cve-record-update", "cve-allocate",
                           # Step 1: the release check's upstream release tags.
                           "tags", "release-list",
                           # Step 3: a CVE ID kept for the next issue, read from the ledger issue and taken off it.
                           "issue-list-label", "issue-comments-contain", "issue-comment"]
"security-issue-fix"    = ["rollup-append", "rollup-fold",
                           "body-field-get", "body-field-set",
                           # Step 10: assignee, milestone and labels on the tracker.
                           "issue-add-assignee", "milestone-list", "milestone-create",
                           "issue-set-milestone", "label-list",
                           "issue-add-label", "issue-remove-label",
                           # vetted-op-git: from a change to an open pull request. Its
                           # labels pass the same scrub as the title and body first: they
                           # are public before the advisory.
                           "git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create",
                           "git-stage", "git-commit", "git-push-branch", "git-pr-create",
                           "pr-add-label", "upstream-label-list", "git-delete-fork-branch"]
# The other skills that publish a change through vetted-op-git (each skill's
# vetted-git-publish.md names its caller and every step granted here; a test
# keeps the two in step). Grant only the skills the project runs; the
# draft-PR flows open the draft with `gh pr create --web --draft`, so they
# need no git-pr-create or pr-add-label.
"issue-fix-workflow"    = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create",
                           "git-stage", "git-commit", "git-push-branch",
                           "git-delete-fork-branch"]
"audit-finding-fix"     = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create",
                           "git-stage", "git-commit", "git-push-branch",
                           "git-delete-fork-branch"]
"release-prepare"       = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create",
                           "git-stage", "git-commit", "git-push-branch",
                           "git-delete-fork-branch",
                           # Step 1c: the release plan on the private tracker's
                           # wiki, read first, then created or updated (a confirmed write).
                           "release-plan-get", "release-plan-put"]
"release-backport-sync" = ["pr-list-milestone", "pr-list", "pr-view", "pr-checks",
                           "pr-comment", "pr-close", "pr-set-milestone",
                           "git-fetch", "git-worktree-add", "git-worktree-remove",
                           "git-backport-pick", "git-stage", "git-commit", "git-push-branch",
                           "git-fast-forward-pr", "git-delete-fork-branch"]
"pr-management-shepherd" = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                            "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                            "git-switch", "git-switch-create",
                            "git-stage", "git-commit", "git-push-branch", "git-pr-create",
                            "pr-add-label", "upstream-label-list", "git-delete-fork-branch"]
"release-audit-report"  = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create",
                           "git-stage", "git-commit", "git-push-branch", "git-pr-create",
                           "pr-add-label", "upstream-label-list", "git-delete-fork-branch"]
"security-submit-to-oss-scan" = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                                 "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                                 "git-switch", "git-switch-create",
                                 "git-stage", "git-commit", "git-push-branch",
                                 "git-pr-create", "pr-add-label", "upstream-label-list",
                                 "git-delete-fork-branch"]
"committer-onboarding"  = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create",
                           "git-stage", "git-commit", "git-push-branch", "git-pr-create",
                           "pr-add-label", "upstream-label-list", "git-delete-fork-branch"]
# Only in a policy whose [repos] upstream is the site repository / apache/magpie.
"release-announce-draft" = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                            "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                            "git-switch", "git-switch-create",
                            "git-stage", "git-commit", "git-push-branch", "git-pr-create",
                            "pr-add-label", "upstream-label-list", "git-delete-fork-branch"]
"setup-upstream-fix"    = ["repo-issue-search", "repo-pr-search", "repo-issue-view", "pr-view",
                           "git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-merge-upstream", "git-switch", "git-switch-create", "git-stage", "git-commit",
                           "git-push-branch", "git-pr-create", "pr-add-label",
                           "upstream-label-list", "git-delete-fork-branch"]
"setup-override-upstream" = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                             "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                             "git-merge-upstream", "git-switch", "git-switch-create", "git-stage", "git-commit",
                             "git-push-branch", "git-pr-create", "pr-add-label",
                             "upstream-label-list", "git-delete-fork-branch"]
# `setup adopt`'s repo-health step: the admin check that picks the management model.
"setup"                 = ["repo-viewer-permissions"]
# The sweep's Step 5, one PR per approved row; `areas:A` alone is the spec sync before a dev bump.
"pre-release-sweep"     = ["git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create", "git-stage", "git-commit",
                           "git-push-branch", "git-pr-create", "pr-add-label",
                           "upstream-label-list", "git-delete-fork-branch"]
"security-issue-import" = ["issue-list-with-bodies", "issue-create-labeled", "rollup-append",
                           # Step 7: put the new tracker on the board in Needs triage.
                           "board-item", "board-add-item", "board-set-status",
                           # Rejections-ledger records for reject-without-tracker dispositions.
                           "issue-comment",
                           # Fold-ins: add an independent finder to an existing tracker's credit.
                           "body-field-get", "body-field-set",
                           # Receipts for reports relayed from a GitHub Security Advisory.
                           "advisory-comment",
                           # Step 1: read a GHSA-relayed report and its discussion.
                           "advisory-view", "advisory-comments",
                           # Step 2a: the duplicate search and its follow-up reads.
                           "issue-search", "issue-view",
                           # Step 2 / 2a: trackers whose body holds a candidate's thread or GHSA ids.
                           "issue-body-contains",
                           # Step 2c: an upstream PR that already fixes the report, and the
                           # code it touches (paths, recent commits, the file itself).
                           "repo-pr-search", "repo-code-search", "cr-path-commits",
                           "repo-file", "repo-file-text",
                           # Rejections ledger: find the ledger issue, and the threads it already records.
                           "issue-list-label", "issue-comments-contain",
                           # After a stopped batch: whether an unknown rollup entry was posted.
                           "issue-comments"]
"security-issue-import-from-scan" = [
                           # Step B: the open-tracker list, the duplicate and precedent
                           # searches, and their follow-up reads.
                           "issue-list-with-bodies", "issue-search", "issue-view",
                           # Step B: the fix-already-public / fixed-since-the-scan check.
                           "repo-pr-search", "pr-view", "pr-diff", "compare",
                           # Step B: the open-work check's upstream issues.
                           "repo-issue-search", "repo-issue-view",
                           # Step B: the release check's upstream release tags.
                           "tags", "release-list",
                           # Step F: a finding's candidate patches, on its new tracker.
                           "issue-comment",
                           # Step D/F, with `report_store.backend: github-wiki`: the
                           # report page on the tracker's wiki.
                           "wiki-page-put", "wiki-page-get", "wiki-page-list"]
"security-issue-import-from-md" = ["issue-create-labeled", "rollup-append",
                                   # Step 5d: a finding's companion files, on its new tracker.
                                   "issue-comment"]
"security-issue-import-from-pr" = ["pr-view-with-body", "issue-create-labeled", "rollup-append"]

# Non-GitHub tracker additions, per import caller.
# Add these to the corresponding existing caller array; preserve base grants.
#
# security-issue-import:
#   jira: tracker-doctor, issue-search, issue-list, issue-list-label,
#         issue-view, issue-comments, issue-comment, issue-create,
#         issue-body, issue-attach
#   local-files: same as jira, plus tracker-pending, tracker-publish
#
# security-issue-import-from-md:
#   jira: tracker-doctor, issue-search, issue-view, issue-create,
#         issue-body, issue-attach
#   local-files: same as jira, plus tracker-pending, tracker-publish
#
# security-issue-import-from-pr:
#   jira: tracker-doctor, issue-search, issue-view, issue-create,
#         issue-set-milestone, issue-body, issue-attach
#   local-files: same as jira, plus tracker-pending, tracker-publish
#
# These are conditional additions, not universal grants.
# issue-list-with-bodies works only with GitHub. The email importer must
# stop on Jira/local-files when this deduplication step is unsupported;
# never bypass the refusal or assume that unmatched reports are new.
# issue-body-contains, issue-comments-contain and issue-triage-replies are
# GitHub-only as well, and refuse by name on the other backends.
#
# Other security callers (sync, fix, CVE allocation, deduplication,
# triage and invalidation) also require their own backend grants.
# Setup derives those from each workflow and the security-tracker contract,
# preserving existing grants and requesting explicit confirmation.
# Do not duplicate TOML keys or grant every operation to every caller.
"security-issue-invalidate" = ["rollup-append", "rollup-amend-latest",
                               # The closing comment on a GHSA-relay-only report.
                               "advisory-comment",
                               # Steps 6b-6e: closing comment, labels, close and board archive.
                               "issue-comment", "issue-add-label", "issue-remove-label",
                               "issue-close", "board-archive-item",
                               # A CVE ID kept for the next issue: the ledger issue, and the tracker's own field.
                               "issue-list-label", "body-field-set"]
"security-issue-triage" = ["issue-view", "issue-comments",
                           # Step 1: the `needs triage` queue, and the CVE selector.
                           "issue-list-label", "issue-search",
                           # Step 2 pre-flight: each queued tracker's latest proposal and its replies.
                           "issue-triage-replies",
                           # Step 2: linked and independent upstream fixes.
                           "repo-pr-search", "repo-code-search", "cr-path-commits",
                           # Step 2 item 7: the release check's upstream release tags.
                           "tags", "release-list",
                           # Step 2 item 8: how far the commit that was read is behind the default branch.
                           "compare-behind",
                           # Step 4: the tracker's labels and colours, to name an existing area or product label.
                           "label-list",
                           # Step 6: the confirmed triage-proposal comment.
                           "issue-comment"]
"security-issue-deduplicate" = ["rollup-append", "rollup-fold",
                                # item 6: regenerate the kept tracker's JSON block.
                                "issue-view", "collaborators", "issue-edit-body",
                                # The dropped tracker's reporter material, carried over.
                                "issue-comments", "issue-comment",
                                # items 4 and 5: the `duplicate` label and the close, in a batch.
                                "issue-add-label", "issue-close",
                                # item 7: keep the dropped side's CVE ID for the next issue.
                                "issue-list-label", "body-field-set", "issue-remove-label"]
"dependency-vulnerability-audit"      = ["osv-query-package", "osv-query-commit", "osv-query-batch"]
"pr-management-triage"  = ["pr-list", "pr-view", "pr-checks", "gql-pr-liveness",
                           "gql-pr-triage-open", "gql-pr-triage-label", "gql-pr-triage-author",
                           "gql-pr-triage-review-requested", "gql-pr-triage-one", "gql-pr-triage-preflight",
                           "gql-main-recent-failures", "runs-action-required", "runs-at-head", "check-runs",
                           "compare-behind", "team-members", "upstream-permission", "viewer",
                           "pr-view-with-body", "pr-triage-recovery-state", "pr-triage-comment-receipt",
                           "pr-add-label", "upstream-label-list", "pr-remove-label", "pr-draft", "pr-ready",
                           "pr-comment", "pr-update-branch", "run-rerun-failed", "run-rerun",
                           "workflow-approve", "pr-close", "pr-reopen"]
"pr-management-code-review" = ["viewer", "upstream-permission", "pr-review-context",
                               "pr-files", "pr-diff", "pr-comments", "pr-reviews",
                               "pr-checks", "pr-list", "pr-list-label",
                               "pr-search-review-requested", "pr-search-mentions",
                               "pr-search-reviewed-by", "pr-search-team-review-requested",
                               "commits-by-path", "repo-file", "label-list",
                               "gql-pr-review-threads", "team-members", "gql-pr-liveness", "gql-cr-open", "gql-cr-pr", "gql-cr-pr-stack", "cr-codeowners-github", "cr-codeowners-root", "cr-codeowners-docs", "cr-pr-template", "cr-viewer-commits", "cr-commit-files", "cr-path-commits", "cr-commit-pulls",
                               "runs-at-head", "workflow-approve", "run-rerun",
                               # The head commit's check runs, read before an APPROVE to confirm real CI
                               # ran there (code-review disposition's secondary check, #2072).
                               "check-runs",
                               # FIXUP disposition: a worktree at the PR head, commit the fixups,
                               # fast-forward the PR's head branch.
                               "git-worktree-add", "git-worktree-remove", "git-worktree-remove-batch",
                               "git-stage", "git-commit", "git-merge-upstream",
                               "git-push-pr-head"]
"pr-management-stats"   = ["viewer", "gql-pr-stats-open", "gql-pr-stats-closed-page",
                           "gql-pr-stats-closed-search", "team-members"]
"pr-management-merge-candidates" = ["viewer",
                               "gql-pr-triage-preflight",
                               "gql-pr-express-ready",
                               "gql-pr-express-one",
                               "pr-live-state",
                               "gql-pr-review-decision",
                               "runs-action-required",
                               "pr-diff"]
"pr-stale-sweep" = ["gql-pr-stale-open",
                    "gql-pr-stale-label",
                    "gql-pr-stale-one",
                    "team-members",
                    "upstream-permission"]
"pr-management-stack-review" = ["viewer",
                                "upstream-permission",
                                "gql-stack-of-pr",
                                "gql-stack-scan",
                                "gql-pr-by-head",
                                "pr-checks",
                                "pr-comments"]
"pr-management-thread-mentor" = ["viewer",
                          "repo-issue-view",
                          "pr-view-with-body",
                          "pr-comments",
                          "team-members",
                          "upstream-permission"]
"reviewer-routing" = ["pr-view-with-body",
                      "repo-issue-view",
                      "commits-by-path",
                      "pr-search-review-requested",
                      "repo-file"]
"issue-triage"          = ["repo-issue-view", "repo-issue-comments", "repo-issue-list",
                           "repo-issue-comment"]
"issue-stale-sweep"     = ["repo-issue-list", "repo-issue-view", "repo-issue-comment",
                           "repo-issue-close"]
"issue-backlog-stats"   = ["repo-issue-list"]
"issue-board-sync"      = ["gql-board-items", "gql-board-open-issues", "gql-board-open-prs"]
# Public Discussions archive reads.
"mail-archive" = [
    "discussions-search-thread-url",
    "discussions-fetch-thread",
    "discussions-list-recent-threads",
    "discussions-resolve-advisory-announcement-url",
    "discussions-publication-signal-url",
]
"license-compliance-audit" = ["repo-view", "repo-tree", "repo-file"]
"flaky-test-triage"     = ["run-list", "run-view", "pr-view"]
"release-verify-rc"     = ["release-list", "release-view", "tags", "repo-file"]
"release-rc-cut"        = ["tags", "repo-issue-comment"]
"contributor-nomination" = ["user-profile", "pr-list", "repo-issue-list"]
"mentoring-welcome"     = ["repo-thread-view", "repo-first-thread-by-author",
                           "repo-issue-comments", "team-members", "repo-issue-comment"]
# Repository settings (see "Repository settings"): the reads for the audit,
# the writes for the apply step, which run through `vetted-op` behind confirmation.
"repo-hardening-audit"  = ["ruleset-list", "ruleset-get", "branch-protection-get",
                           "environment-list", "environment-get", "environment-branch-policies",
                           "secret-names", "environment-secret-names",
                           "variable-names", "environment-variable-names",
                           "actions-permissions", "actions-selected-actions",
                           "actions-workflow-permissions", "actions-fork-pr-approval",
                           "repo-settings", "immutable-releases", "dependabot-alerts-status",
                           "repo-viewer-permissions",
                           # Live release branches and their workflow files.
                           "run-list", "repo-tree", "repo-file-text", "branch-heads",
                           # H-ASF-06 (asf profile): the allowlist, its sub-issues, and the
                           # one comment per sub-issue the maintainer confirms.
                           "asf-allowlist", "asf-allowlist-issues", "asf-allowlist-report"]
# Writes that only add or tighten protection. `environment-put` is left out on
# purpose: it can lower a wait timer (see "Repository settings").
"repo-hardening-apply"  = ["ruleset-create", "environment-branch-policy-add",
                           "repo-set-pr-option", "actions-restrict-workflow-permissions",
                           "repo-enable-security-feature",
                           # Read-back after each write.
                           "ruleset-get", "environment-get", "environment-branch-policies",
                           "actions-workflow-permissions", "repo-settings",
                           "dependabot-alerts-status", "repo-viewer-permissions",
                           # H-ASF-06 pin targets (asf profile).
                           "asf-allowlist", "asf-allowlist-issues",
                           # The file changes: one local commit, then the PR the user confirms.
                           "git-fetch", "git-worktree-add", "git-worktree-sync",
                           "git-worktree-remove", "git-worktree-remove-batch", "git-rebase", "git-cherry-pick",
                           "git-switch", "git-switch-create",
                           "git-stage", "git-commit", "git-push-branch", "git-pr-create",
                           "git-delete-fork-branch"]
# A maintainer's own mid-session change (bounded by the policy's fork, upstream,
# and pr_base; pr-management-code-review stays limited to git-push-pr-head).
"maintainer-publish"    = ["git-fetch", "git-worktree-add", "git-worktree-remove",
                           "git-stage", "git-commit", "git-push-branch", "git-pr-create"]
```

`mentoring-welcome` reads the opening post and author association with `repo-thread-view`.
For `NONE`, `repo-first-thread-by-author` returns the author's earliest visible issue or PR in the upstream repository, including closed threads.

**A second policy, for the security records site.** A project that publishes its
security records to a site repository through pull requests
([`advisory_records`](https://github.com/apache/magpie/blob/main/docs/security/advisory-records.md#publishing-through-a-pull-request))
gives that repository its own policy, so the project's policy never names a second
repository to push to. It lives in the site checkout's personal layer
(`<site checkout>/.git/apache-magpie/tools/vetted-ops/config.toml`), is approved
like any other (a copy in `~/.config/apache-magpie/vetted-ops/`), and grants
`security-issue-sync` the git steps of the records pull request and nothing else;
`security-issue-sync` names it with `--policy-from <site checkout>` on every call.
Only in a policy whose `[repos] upstream` is that site repository:

```toml
workspace = "/tmp/agent-scratch"

[repos]
upstream = "acme/product-site"

[git]
pr_base = "main"
# The pull request adds a published record, which names its identifier: the one
# term git-pr-create lets through here. Never in the source repository's policy.
published_terms = ["CVE id", "CVE"]
# ...and only for a branch that changes nothing outside the records directory.
published_paths = ["content/security/json"]
# Optional, a records-site policy only (one with published_paths): the site's own hooks
# (.pre-commit-config.yaml) cannot run in the sandbox, which cannot read the site checkout's
# .git; "skip" lets vetted-op-checks --skip-site-hooks record them as skipped. A records pull
# request changes only the files under published_paths, and the site's CI runs the hooks on it.
# Unset (the default): vetted-op-checks refuses, and the skill hands over the commands instead.
# site_hooks = "skip"

[callers]
# Only in a policy whose [repos] upstream is the advisory_records site repository.
"security-issue-sync" = [# The site's current records at the base branch, read from the forge
                         # (the sandbox cannot read the site checkout).
                         "repo-file", "repo-tree",
                         "git-fetch", "git-worktree-add", "git-worktree-remove", "git-worktree-remove-batch",
                         "git-stage", "git-commit", "git-push-branch", "git-pr-create",
                         "git-delete-fork-branch"]
```

**Patterns for milestones a project mints on a schedule.** `milestones` can
gain a sibling `milestones_patterns` list of regular expressions. A milestone
parameter then accepts a listed value or one that a pattern matches *in full*
(`fullmatch`, so `Providers 2026-11-17 extra` does not pass). A project that
cuts a dated milestone every release wave declares its shape once instead of
editing and re-approving the policy for each wave. A pattern-matched value must
also be a plain name: 1 to 100 characters, no leading or trailing space, the
plain space as its only whitespace, no `,` `"` or `\`, and no Unicode control,
format or line-separator character, whatever the pattern allows. The patterns
are checked when the policy loads: one that does not compile, or that matches
the empty string (`.*`, `''`), is refused, so a pattern is always a real
constraint. The milestone list may be replaced entirely by its patterns.
`upstream_labels` takes patterns the same way (below). No other list does, and
the policy refuses one that tries: the tracker's `labels` drive the security
lifecycle, and logins have their own format check, so both stay listed by name.

**Upstream labels: families, the repository's own labels, and the guard.** An
upstream label (the `label` of `pr-add-label`, `pr-remove-label`,
`repo-issue-add-label`, `repo-issue-remove-label` and the label-filtered reads)
is admitted when `upstream_labels` names it. Two opt-ins widen that, both for
plain names only:

- `upstream_labels_patterns`: full-match patterns, as for milestones, so a
  label family such as `area:[a-z-]+` or `family:[a-z-]+` needs no entry per label.
- `upstream_labels_from_repo = true`: any label the upstream repository already
  defines, read with `upstream-label-list` just before the call, and only when
  neither the list nor a pattern decided. A label the repository lacks is
  refused, so this never creates one, and only an exact spelling matches:
  the label that passed the guard is the one `gh` gets. A list that cannot be read admits nothing.

Neither route admits a **guarded** label to a write: one that makes the forge
act, such as starting CI with the project's secrets, merging, releasing,
backporting or deploying. `upstream_labels_guarded` lists the guard patterns
(searched anywhere in the label; add `(?i)` for any case). Without the key the
defaults apply: `ci` and `test`/`tests`/`testing` as words, and `merg`,
`release`/`releasing`, `backport` and `deploy` anywhere, so `use project ci`, `safe to test`
and `automerge` are guarded and `latest` is not. A guarded label still passes
when `upstream_labels` names it exactly: that entry is the policy author's
decision that the agent may apply it. `upstream_labels_guarded = []` turns the
guard off. A read that only filters by a label is not guarded.

```toml
upstream_labels = ["ready for maintainer review", "use project ci"]
upstream_labels_patterns = ['area:[a-z-]+', 'kind:[a-z-]+']
upstream_labels_from_repo = true
# Replaces the defaults:
# upstream_labels_guarded = ['(?i)\bci\b', '(?i)ok to run']
```

A value missing from a list is refused with exit `5` and a JSON line naming the
key to add it to; see
[A value the policy does not list](#a-value-the-policy-does-not-list).

Grant the narrowest set that lets a skill finish its job: `pr-management-stats`
is a read-only dashboard, so it gets no write operation at all, and a
prompt-injection payload in a PR title cannot talk it into one.

The policy *contents* are never supplied on the command line: no flag adds a
repo, a caller, or an operation. What `--config` selects, for a dry run,
`policy` or `list-ops`, is *which policy file* applies, so a caller's reach is
bounded by the policy files that already exist on disk and by who may write
them — not by the absence of a flag. The `deny` rules and the file's location
are what close that surface; see
[Wiring it into settings](#wiring-it-into-settings).

**No entry point takes `--config` for an operation that runs.**
`vetted-op-read`, `vetted-op` and `vetted-op-tracker` run outside the sandbox, so a policy they
act on must be one the agent cannot write. An agent-written policy could set
`workspace` to a private directory such as `~/.ssh` (owned by you and mode 0700,
so it passes the workspace check) and post a key from it as a comment on a
repository it chose, or aim a read's `[endpoints]` at another host.
To use another repository's policy, name its checkout with `--policy-from`:
it must be a checkout your `operator-git.toml` lists, with an approved policy.
So they refuse `--config`, and they act on the discovered
policy — `.apache-magpie-overrides/tools/vetted-ops/config.toml`, else a
personal-layer copy — **only when it is byte-for-byte this checkout's copy in
`~/.config/apache-magpie/vetted-ops/`**. Discovery starts from the working
directory, which the agent picks, and a directory renamed into place gets past
any deny glob; the approved directory is outside every sandbox-writable root and
`Edit`-denied, so nothing the agent can do puts a policy there. A planted copy of
an approved policy gains nothing.

Approve a policy in your own terminal, from the checkout, after every change to it:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-approve
```

It finds the policy the way the write entry points do, validates it, shows it in full the first time
and as a diff against the approved copy after that, asks, and on `y` writes this checkout's copy.
It refuses without an interactive terminal and has no flag that skips the question:
approving is your act, so it is never in `sandbox.excludedCommands` and an agent cannot run it for you.
The write dispatchers' refusal and `vetted-op-read approval-status` (as `approve_command`) print it with the `cd` to the checkout filled in.
By hand, the same approval is:

```bash
mkdir -p ~/.config/apache-magpie/vetted-ops && cp .apache-magpie-overrides/tools/vetted-ops/config.toml ~/.config/apache-magpie/vetted-ops/<project>.toml
```

`<project>` names the checkout: the main checkout's basename, lowercased, then `-` and the first sixteen hex digits of the SHA-256 of its resolved path (`magpie-3fa9c1d2e07b4a61.toml`).
Only a plain slug is used for the basename part (lowercase letters, digits, `-` and `_`), else `policy`:
the checkout name is text the agent can choose, and the name lands in a command you run.
The refusal prints this command with the name filled in too.

**The main checkout is authoritative; its worktrees reuse its approval.**
A linked worktree resolves to its main checkout, so every worktree whose policy is byte-for-byte the main checkout's approved one acts on that approval, with nothing more to approve.
Only the main checkout's policy is ever approved: `vetted-op-approve` run in a worktree approves the main checkout's policy, never the worktree's,
so a branch that changes the policy (a PR adding a grant, say) stays refused until the change is in the main checkout and approved there,
and cannot replace the approval the main checkout and its other worktrees rely on.
The refusal in such a worktree says so and points at the main checkout.
A worktree of a bare repository has no main checkout and stands on its own.
Two checkouts never share a file, even when they declare the same `short_name` or `[repos]` pair (a project and its private security tracker, say).
Moving or re-cloning a checkout changes its name, so the policy asks to be approved again there.

**Only the checkout's own copy approves.**
A copy under any other name approves nothing: not an earlier copy left after a move,
not another checkout's copy of the same bytes, and not a copy under the names used before (`short_name` from `project.md`, such as `magpie.toml`).
Otherwise a stale, wider policy would keep its approval, and an agent able to write the checkout could put those bytes back.
After upgrading from those names, approve each project once with `vetted-op-approve`; delete the old copies whenever you like.

The home directory comes from the password database, not `$HOME`, and so does a
`~` in the policy's `workspace`. Every policy file and every body is opened one
path component at a time without following symlinks, so the file read is the
file checked. The `workspace` itself must not run through a symlink either: an
approved policy is the user's, but the directory it names is not, and one
swapped for a link to a private directory such as `~/.ssh` (yours, mode 0700)
would otherwise pass the workspace checks and turn its files into bodies. Name
the workspace by its real path (on macOS, `/private/tmp/…` rather than `/tmp/…`).
`--dry-run`, `policy` and `list-ops` need neither approval nor discovery, and
still accept `--config`: they publish nothing.
The exception is a dry run of a procedure or wiki operation, which still runs its reads:
it refuses `--config` and needs the approved policy, as the operation itself does. `vetted-op-read approval-status`
reports whether the discovered policy is approved (see
[Is the policy approved?](#is-the-policy-approved)).

`upstream` is required; **`tracker` is optional**. A project whose skills only
touch public work has no tracker to name, and requiring one would fail every
operation at load time over a value most of them never read — including
upstream-only reads like `viewer` and `pr-diff`. Omit it and those keep working;
an operation that addresses the tracker refuses by name instead:

```text
vetted-op: refused: this operation addresses the tracker, which the policy
does not configure. Declare `tracker` under [repos] to enable it;
upstream-only operations are unaffected.
```

The refusal happens in the builder, before any argv exists, so a tracker
operation can never fall back to `upstream` — which is the outcome that would
matter, since it would publish embargoed content to a public repository.
*Absent* is allowed; *present but malformed* is still a load error, because a
typo'd repo points operations somewhere unintended.

## CLI

```bash
vetted-op list-ops                          # the catalogue
vetted-op policy                            # resolved policy, as JSON
vetted-op --caller <name> <operation> [param …]
vetted-op --caller <name> <operation> [param …] --dry-run   # print argv, run nothing
```

Exit codes: `0` ok, `2` usage, `3` refused by policy or validation, `4` the
underlying command failed, `5` a value the policy's `[values]` does not list
(see [A value the policy does not list](#a-value-the-policy-does-not-list)).

### A value the policy does not list

An enum-gated parameter (a label, milestone, assignee, state, close reason, board column or ecosystem)
that is a plain name but not in its `[values]` list is refused with exit `5`, on every entry point,
reads and dry runs included, before anything runs.
The value never reaches `gh`, the HTTP client or a tracker backend; on a non-GitHub tracker the check runs before the translation.
stderr carries the usual human line, then **one JSON object line per refused value**:

```text
vetted-op: refused: value 'family:tools' is not in [values] upstream_labels (parameter 'label' of 'pr-add-label'): …
{"refused": "unlisted-value", "operation": "pr-add-label", "caller": "setup-upstream-fix", "parameter": "label", "value": "family:tools", "key": "upstream_labels", "policy": "/…/.apache-magpie-overrides/tools/vetted-ops/config.toml", "approved_copy": "/…/.config/apache-magpie/vetted-ops/<project>.toml"}
```

- `key` is the `[values]` key a reviewed policy change would add the value to; `policy` is the discovered policy file, and `approved_copy` the path the re-approval `cp` writes.
- `issue-create-labeled` prints one line per unlisted label in its `labels` array (key `labels`), all of them in one refusal.
- A batch (`batch-check`, `vetted-op-tracker-batch`, `…-unprompted`) checks the whole manifest, then prints one line per unlisted value with an extra `"entry": <index>`; any other fault in the manifest refuses at once with exit `3`.
- A milestone that matches neither `milestones` nor `milestones_patterns` gets the same shape, with key `milestones`.
- Exit `3` stays for everything else and prints no JSON line: an unknown operation, a caller not granted it,
  a malformed value (a leading `-`, or an unlisted value that is not a plain name: control or format characters, `,` `"` `\`, over 100 characters),
  and a policy that declares **no** list for the key at all, which is a configuration error, not one missing value.

The allowlist is unchanged: only the user widens it, by editing the policy and re-approving the copy.
Skills handle exit `5` with the shared
[`unlisted-value-ask`](https://github.com/apache/magpie/blob/main/tools/dev/blocks/unlisted-value-ask.md) block.

### The label dispatcher

`vetted-op-label` adds or removes one upstream label without a prompt.
It is `vetted-op` with everything but `pr-add-label`, `pr-remove-label`, `repo-issue-add-label` and `repo-issue-remove-label` made unreachable,
whatever the policy grants the caller, and with one more refusal:
a label any guard matches is refused even when `upstream_labels` names it exactly.
The guards are the framework's defaults (`ci`, `test`, `merg`, `release`, `backport`, `deploy`; see
[Configuration](#configuration), *Upstream labels*) plus the policy's `upstream_labels_guarded`,
so a policy that narrows or empties its guards relaxes `vetted-op`, never this entry point.
Such a label (one that starts CI with the project's secrets, merges, releases or deploys) still runs through `vetted-op`, behind the prompt.
Everything else is the same as `vetted-op`: the caller's grant, the approved policy only (`--config` refused), the unlisted-value offer (exit `5`),
and the agent-guard rules a skill contributes for `pr-add-label`, which see a `vetted-op-label` call as they see a `vetted-op` one.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label --caller pr-management-triage pr-add-label 123 "area:scheduler"
```

It belongs in `sandbox.excludedCommands` and in `permissions.allow`, or in `ask` for an operator who wants every label change confirmed;
the write dispatchers' `vetted-op *` ask rule does not match it.

### Where do the dispatchers start from?

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read source
# {"stable": "~/.claude/magpie/vetted-ops", "kind": "plugin", "resolves_to": "/Users/me/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/0.9.0/tools/vetted-ops"}
```

Every skill launches the dispatchers from `~/.claude/magpie/vetted-ops`, and what that path is depends on how Magpie is installed:

| Install | `~/.claude/magpie/vetted-ops` | `kind` |
|---|---|---|
| Marketplace | a link into the `magpie-vetted-ops` plugin's cache, kept by its session hook | `plugin` |
| Pinned snapshot | a real copy of `<snapshot-dir>/tools/vetted-ops`, made by `setup` and refreshed by `setup update` | `copy` |
| Framework checkout | a link into the main checkout's `tools/vetted-ops`, made by `setup`'s self-adoption | `checkout` |

The plugin cache and a copy sit under `~/.claude`, which the sandbox cannot write.
A checkout link runs code the agent can edit, outside the sandbox, so agent-guard asks before every launch through one, `vetted-op-read` included.
The plugin's hook moves only a link into its own cache; a copy or a checkout link is left alone.
`source` prints that path's `kind` and where it resolves (`missing` when nothing is there); like `approval-status`, it takes no option or parameter and never prompts.

### The protected uv cache

The dispatchers and the tools they start run outside the sandbox, but uv otherwise resolves and reuses environments from `~/.cache/uv`, which the sandbox can write.
That would let a sandboxed command influence the environment an outside-sandbox dispatcher later runs.
The stable path carries a `vetted-op` launcher that sets `UV_CACHE_DIR` to the protected cache and then starts uv:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage pr-view 12
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-sync rollup-fold 212 2890012345 "Legacy status"
~/.claude/magpie/vetted-ops/launcher/vetted-op --caller security-issue-sync issue-comment 212 <workspace>/comment.md
```

The first argument selects the console script. Without one, the write dispatcher `vetted-op` runs.
The plugin's session hook publishes a directory per installed version under
`~/.local/share/apache-magpie/vetted-ops/uv-cache/` and points `current` at the newest installed version, so an older session does not move it back after an upgrade.
A missing or unwritable cache fails closed with the directory to create; the launcher never falls back to `~/.cache/uv`.
A maintainer running from a checkout may set `MAGPIE_VETTED_OPS_UV_CACHE` to another directory, but not inside the project or a sandbox-writable root.
The launcher imposes the same check on the `uv` it resolves from `PATH`.
"The project" is the working directory, the checkout it is in and, for a linked worktree, the main checkout.
A repository at the home directory itself (dotfiles) does not count.

The dispatcher looks up `gh`, `git` and `uv` the same way.
The launcher and the dispatcher take the project, `~/.cache`, `$XDG_CACHE_HOME`, the temporary directories and relative entries off `PATH`, for themselves and for every program they start.
Homebrew, `/usr/local/bin`, `~/.local/bin`, Nix profiles, and mise and asdf shims stay.
When a program is only in a directory that was taken off, for example a project's `.venv/bin`, the operation is refused with the path that was found: install the program outside the project and retry.
The launcher also unsets the variables that would point uv or Python at other code or another environment: `PYTHONPATH`, `VIRTUAL_ENV` and the like, and every `UV_*` variable but the cache directory it sets itself.
A setting uv needs on your machine, such as a package index or `native-tls`, goes in your own `~/.config/uv/uv.toml`, which the launcher leaves in force.

The skills, the permission rules and the sandbox exclusions all name this launcher, and nothing else: the older `uv run --project ~/.claude/magpie/vetted-ops …` and `uvx --from ~/.claude/magpie/vetted-ops …` forms are no longer allowed or excluded.
Because the rules match the bare launcher command line, a launch with `MAGPIE_VETTED_OPS_UV_CACHE` set in front of it runs inside the sandbox and fails there.

### Is the policy approved?

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read approval-status
# {"policy": "/work/repo/.apache-magpie-overrides/tools/vetted-ops/config.toml", "approved": false, "approved_dir": "/Users/me/.config/apache-magpie/vetted-ops", "approve_command": "cd /work/repo && ~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-approve", "note": null}
```

`approval-status` tells a sandboxed session whether the entry points would act on the policy it works with.
After a policy change merges, the approved copy is stale until the user copies the policy again, and the first read or write is refused;
the sandbox cannot read `~/.config/apache-magpie/`, so without this subcommand a skill cannot see that coming.
It discovers the policy from the working directory exactly as `vetted-op-read`, `vetted-op`, `vetted-op-tracker` and `vetted-op-git` do, and compares it byte for byte with the approved copies, as they do.
It prints one JSON object and nothing else: `policy` (the discovered path, or `null` when there is none), `approved` (`true` only when this checkout's approved copy matches), `approved_dir`, and `approve_command` (the `vetted-op-approve` line the user runs, with the `cd` to the main checkout, or `null` when there is no policy), and `note`: in a linked worktree whose policy differs from the main checkout's, `approve_command` is `null` and `note` says the change takes effect once it is in the main checkout and approved there; otherwise `null`.

- It never prints a file's content, parses nothing and runs nothing, so it needs no approval itself.
- It takes no `--config`, `--caller`, `--save`, `--dry-run` or parameter; any of them is a usage error (exit `2`).
  Discovery only: an explicit path would let it probe whether an arbitrary file exists or matches an approved policy.
- A symlink on the committed policy path is refused (exit `3`), as on the write entry points.
- It exists on `vetted-op-read` only, which is allowlisted and excluded from the sandbox, so the check never prompts.

When `approved` is `false`, the user reviews the policy and approves it again in their own terminal, with the command under [Configuration](#configuration).

### What the sandbox hides: host-probes

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read host-probes
# {"rc": {".bashrc": {"state": "absent"}, ".zshrc": {"state": "read", "sources": ["$HOME/.config/apache-magpie/agent-iso.sh"], "alias_claude_iso": false}},
#  "uv_config": {"state": "read", "cache_dir": "/Users/me/.local/share/uv-host/cache"},
#  "agent_iso": {"state": "same", "copy_sha256": "…", "source_sha256": "…"},
#  "comdev_mcp": {"state": "read", "upstream_main": "e35c…", "servers": [{"server": "ponymail", "server_dir": "/Users/me/code/comdev/mcp/ponymail-mcp", "root": "/Users/me/code/comdev", "head": "e35c…", "upstream": "e35c…", "state": "current"}]}}
```

`setup-upgrade`, `setup-isolated-setup-update` and `setup-isolated-setup-verify` need a few facts that sit in files the sandbox denies, and used to hand the user a command to paste for each.
`host-probes` reads them outside the sandbox and prints one JSON object of derived facts, never a file's content:

| Key | Reads | Reports |
|---|---|---|
| `rc` | `~/.bashrc`, `~/.zshrc` | per file: `state`; the path each `agent-iso.sh` / `claude-iso.sh` source line names (at a line start or after `&&`, `\|\|`, `;`, `then`); whether `alias claude=claude-iso` is set |
| `uv_config` | `~/.config/uv/uv.toml` | the `cache-dir` value only (the file can also hold index credentials), or `null` |
| `agent_iso` | `~/.config/apache-magpie/agent-iso.sh` | `same`, `differs`, `absent`, `no-source` or `unreadable` against the `magpie-security-tools` plugin's copy, with both SHA-256 digests |
| `comdev_mcp` | `~/.claude.json` | for each `ponymail` / `apache-projects` registration (an absolute `index.js` only, never a `.mcp.json`): whether its checkout is an `apache/comdev` clone on `main` at upstream `main` (`current`, `differs` with a compare link, `not-on-main`, `foreign-origin`, `not-a-checkout`, `unknown`) |

- It is a read and writes nothing: the comdev comparison asks `https://github.com/apache/comdev.git` with `git ls-remote` from no checkout, instead of fetching into the user's.
  Refreshing a checkout stays with `comdev-mcp-check --refresh`, which the user runs.
- Every git call in a checkout runs with `core.hooksPath=/dev/null` and an empty `core.fsmonitor`, so nothing the checkout configures runs.
- A file is opened non-blocking and read only when it is a regular file of at most 4 MiB, so a FIFO or a huge file cannot stall it; a value longer than 1024 characters or holding a control character is reported as `null`, never echoed.
- It takes no option or parameter (exit `2` otherwise), so it cannot be aimed at another file, and exists on `vetted-op-read` only, which is allowlisted and excluded from the sandbox, so it never prompts.

The skills save the object to their scratch directory with the file-writing tool (the excluded command line cannot carry a redirection) and pass it to the isolated-setup checker as `setup_preflight.isolated_verify check --host-probes <file>`, which decides checks 4 and 19b from it for the files it could not read.

### Adding the framework's grants in one step

A new framework version often grants a skill one more operation in the [`[callers]` example](#configuration) (a new `git-*` step, say).
`vetted-op-grant` adds such grants to the policy and approves the result, behind one confirmation:

```bash
# In the sandbox: what the example grants the policy's callers and the policy lacks, and why.
uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-grant plan [--json]
# Outside the sandbox, behind its prompt: add exactly these pairs and approve.
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-grant add <caller>:<operation> [<caller>:<operation> …]
```

`plan` prints each missing grant with the comment the example gives for it, the callers the example grants only in some policies (not compared), and the `add` command that grants the rest.
`add` writes the policy in place and the same bytes to its approved copy, and prints the diff and the reasons.
It refuses, and writes nothing, unless all of these hold:

- the policy on disk is byte for byte its approved copy, so it never approves a change you have not reviewed (a teammate's merged policy edit, say: approve that with `vetted-op-approve` first);
- every pair is in the example of the installed package `add` runs from, for that caller, and not already granted;
- the caller is one the policy declares, and one the example grants without a condition (a caller under `# Only in a policy whose …` is granted by hand, as is a new caller);
- the edit only inserts lines (or one comma after an array's last element), and the result parses to the old policy plus exactly those operations;
- the policy has not changed since `add` read it, so an edit saved meanwhile is never overwritten.

If writing the approved copy fails, the policy is put back as it was, so a failed `add` leaves both files untouched.

The example is shipped inside the package as `caller_grants.toml`, a copy of the README's first `[callers]` block that a test keeps equal, so neither the repository nor an argument decides what may be added.
`add` belongs in `sandbox.excludedCommands` and `permissions.ask`, never `allow`: its prompt is your approval, and the agent-guard and `sandbox-lint` checks hold it there.
Under an auto-approving permission mode that prompt is answered by the mode, not by you; the byte-for-byte rule still limits what it can approve to the framework's own example.
A committed policy is left as a working-tree change: commit it so every checkout gets the grants.

### One resolution, also used by the guard

Which policy a command acts on, and which repository its `[repos] upstream` names, is decided in exactly one place:
[`policy_source.py`](src/vetted_ops/policy_source.py).
The CLI and batch dispatcher share the same discovery and checkout checks. The resolver also ships with the guard so it can use those rules to identify the label write's upstream.
The guard cannot import this package (it runs as a single file, with no installed environment), so it carries a generated copy, `tools/agent-guard/src/agent_guard/policy_source.py`; `tools/dev/sync-policy-source.py` writes it, and its pre-commit hook fails when the two differ.
Nothing in that path executes: the files are read, authorised and parsed, and the dispatcher is never run to ask it.

### Saving a read instead of printing it

```bash
vetted-op-read --caller pr-management-triage --save triage-pages.json gql-pr-triage-open
# {"saved": "/tmp/agent-scratch/saved/triage-pages.json", "bytes": 482113}
```

`--save NAME` writes a **read** operation's output to `<workspace>/saved/NAME`
and prints one JSON line instead of the output itself. It exists for reads too
large to carry through the caller's context — a full triage sweep is hundreds of
kilobytes — which a deterministic tool then reads from the file.

- Only reads: a write, or a procedure, with `--save` is refused.
- `NAME` is one path component (`[A-Za-z0-9][A-Za-z0-9._-]*`, at most 100
  characters).
- **`--save` never widens what the caller can write.** `vetted-op-read` runs
  outside the sandbox, and the policy's `workspace` names a directory without
  proving who may write there. `--save` therefore writes only into a `<workspace>/saved/`
  directory that **already exists and holds a regular `.vetted-ops-save`
  file** — it creates neither. Whoever made them, you or a sandboxed agent
  inside its own writable roots, could already write there. Create them once:

  ```bash
  mkdir -p -m 700 <workspace>/saved && touch <workspace>/saved/.vetted-ops-save
  ```

- The workspace passes the same ownership and mode checks as for body files;
  `saved/` must be yours and closed to group and world. The output goes to an
  exclusively created temporary file, written `0600`, then renamed over `NAME`,
  so a symlink or hard link planted under that name is replaced, never written
  through. Every path is opened with `O_NOFOLLOW` relative to the checked
  workspace.
- An HTTP read saved this way still never touches any other path.
- **Old saved reads are pruned.** Saved reads carry tracker and pull-request
  text, and the workspace outlives the session, so each `--save` also removes
  entries of `saved/` older than `saved_retention_days` (under `[values]`; a
  whole number of days, default 7). Only regular files and symlinks you own
  are removed, relative to the same `saved/` descriptor and without following
  a link; the marker, dot-files, subdirectories and the file just written stay.

### Searching the upstream repository

```bash
vetted-op-read --caller security-issue-triage repo-pr-search "credentials redirect"
vetted-op-read --caller security-issue-triage repo-code-search "IMAP_SOURCE_SSL"
```

| Operation | Kind | Parameters | Notes |
|---|---|---|---|
| `repo-pr-search` | read | `query` | `gh search prs` on the policy-pinned upstream, open and closed, up to 100 results. |
| `repo-issue-search` | read | `query` | `gh search issues` on the policy-pinned upstream, open and closed, issues only (no pull requests), up to 100 results. |
| `repo-code-search` | read | `query` | `gh search code` on the upstream default branch; returns paths and URLs only. |

Free-text search is otherwise kept out of the catalogue. These three, like the
tracker's `issue-search`, are bounded: the repository comes from policy, and the
`query` is plain words — one line, at most 200 characters, no `:` (so no
`repo:` / `org:` / `is:` qualifier can re-aim or reshape it), no `(` or `)` and
no uppercase `OR` / `AND` / `NOT` word (GitHub reads only those as operators; `gh` appends the pinned `repo:` after the
words, and a group or operator could set a clause apart from it), no leading `-`,
and passed after `--`. They let a read-only gatherer check whether something was
already fixed upstream without a raw `gh search` outside the dispatcher.
Grant them per caller like any other operation.

### Scanning the tracker for identifiers and replies

```bash
vetted-op-read --caller security-issue-import issue-body-contains "19d2f402867e957e,GHSA-xxxx-xxxx-xxxx"
vetted-op-read --caller security-issue-import issue-comments-contain 42 "19d2f402867e957e"
vetted-op-read --caller security-issue-triage --save replies.json issue-triage-replies "needs triage"
vetted-op-read --caller security-issue-import repo-file-text docs/security.md main
```

| Operation | Kind | Parameters | Returns |
|---|---|---|---|
| `issue-body-contains` | read | `ids` | `{scanned, complete, matches}`: the tracker issues, open and closed (up to 1000), whose body holds any of the ids, each `{number, title, state, url, matched}`; never the bodies. `complete` is false when 1000 issues were read. |
| `issue-comments-contain` | read | `number ids` | one JSON line per comment of one tracker issue holding any of the ids: `{id, url, author, created_at, body, matched}`, every page. |
| `issue-triage-replies` | read | `label` (policy `labels`) | one JSON line per open tracker issue carrying the label, every page: its latest comment whose first non-blank line is `**Triage proposal**` and which has a line beginning `**Proposed disposition: ` (or `null`), and every comment after it, each `{author, author_association, created_at, url, body}`. Reads each issue's last 100 comments; `comments_total` above `comments_read` says some were not read. |
| `repo-file-text` | read | `path ref` | one upstream file at a ref, decoded; `repo-file` returns it base64-encoded, as the contents API does. Both refuse a directory (list it with `repo-tree`) or a file too large for the contents API to encode. |

`ids` is one comma-separated parameter of 1 to 50 literal identifiers: a GHSA id, or 8 to 200 characters of
letters, digits and `._@+=-`, starting with a letter or digit and holding at least one digit
(a mail thread id, an archive hash, a bare Message-ID, a CVE id), so a plain word is never one.
The match is a literal substring test by `gh`'s own `--jq`, not a GitHub search, which can miss an id
wrapped in backticks and, through `issue-search`, cannot `OR` several: the ids are embedded as a JSON array
of strings, which the pattern leaves no character to break out of. The three tracker scans are GitHub-only
and refuse by name on the other [tracker backends](#tracker-backends).

### The Vulnogram CVE-tool operations

The ASF CVE tool's client, `vulnogram-api-*`, reads an OAuth session from
`~/.config/apache-magpie/`, which the sandbox denies, so a sandboxed agent could
only hand each push or allocation to the user. Excluding the client from the
sandbox as it is would also hand over its flags: `--credentials` (a session
file the agent wrote, naming a host of its choosing) and the
`--allow-state-downgrade` / `--allow-product-change` / `--replace-references`
overrides. Three operations run it instead, outside the sandbox through
`vetted-op`, with a fixed argv:

| Operation | Parameters | Runs |
|---|---|---|
| `cve-record-fetch` (read) | `pmc cve_id` | `vulnogram-api-record-fetch --pmc <pmc> --cve-id <id>` |
| `cve-record-update` (write) | `pmc cve_id body` | `vulnogram-api-record-update --pmc <pmc> --cve-id <id> --json-file -`, the record on stdin |
| `cve-allocate` (write) | `pmc title` (title a workspace file) | `vulnogram-api-allocate --pmc <pmc> --title <title>`; the client refuses a token held for another PMC |

- The client is the copy shipped in this plugin beside vetted-ops
  (`tools/cve-tool-vulnogram/oauth-api`, resolved like the tracker backends),
  never a path the agent can write.
- Every operation names the PMC (`cna_private_owner` in `project.md`), so a
  user who holds tokens for several PMCs always acts with the token of the PMC
  they approved; the client refuses when it holds none for that PMC.
- The PMC must be one the policy lists in `[values] pmcs`, so a session working
  on one project can never use a token the user holds for another PMC.
  A policy without `pmcs` refuses all three operations and names the key;
  adopters upgrading add `pmcs = ["<pmc>"]` (their `cna_private_owner`).
- The record travels on stdin as the bytes vetted-ops read from the workspace,
  so no second open can swap them. None of the override flags is reachable, so
  the record commands' merge-mode guards always apply.
- The child gets an allowlisted environment: `HOME` from the password
  database, `PATH` set to the directory of the absolute `uv` binary followed by
  the system directories, plus locale. No `VULNOGRAM_*` session override, no
  `PYTHON*`, `UV_*`, `DYLD_*` or `LD_*` variable and no `TMPDIR` (sandbox-writable
  inside the harness, and where uv builds) reaches it, so the session is always
  the user's own default file and nothing the caller exports changes what Python
  or uv load.
- `cve-record-update` parses the record before it is sent and refuses it unless
  its `cveMetadata.cveId` is the target id (the client posts to `--cve-id`
  whatever the document says), and refuses a top-level `go` key, which Vulnogram
  reads as a request envelope rather than record content.
- Publishing (`vulnogram-api-record-publish`) has no operation. The move to
  `PUBLIC` is the CVE tool administrators' (it is the `cve.org` submission),
  and the client refuses it unless `cve.org` already has the record, so it
  stays a hand-run catch-up command. For the same
  reason `cve-record-update` always passes `--no-promote-to-public`: a push
  that would move `CNA_private.state` to `PUBLIC` from any other state
  (including a first push) is refused, while re-pushing a record that is
  already `PUBLIC` is unaffected.
- `cve-record-update` may also be an entry of a [batch](#batches-of-private-tracker-writes),
  which refuses any record carrying `PUBLIC` before anything runs.

Grant them to the callers that push records or allocate:
`cve-record-fetch` and `cve-record-update` to `security-issue-sync` and
`security-cve-allocate`, and `cve-allocate` to `security-cve-allocate`. The
user still runs `vulnogram-api-setup` once per login session to approve the
tokens; nothing here can mint one.

### The project board

A GitHub-backed tracker can keep a Projects V2 board, one `Status` column per lifecycle state.
The board's node id, its `Status` field id and the column → option-id map come from the policy
(`board_project_id`, `board_status_field_id`, `[values.board_columns]`); an operation run under a
policy without them is refused by name.

| Operation | Kind | Parameters | What it does |
|---|---|---|---|
| `board-item` | read | `number` | One tracker issue's node id, and its item on the configured board, archived ones included: `{node_id, item}` with `item` `null` when the issue is not on the board, else `{item_id, status, archived}`. |
| `board-items` | read | — | Every item still on the board, every page, one JSON line each: `{item_id, type, repo, number, state, labels, status}`. The sweep uses it to find anything that is not a security tracker. |
| `board-add-item` | write | `content_id` | Add an issue (by its node id, from `board-item`) to the board; returns the item id. Idempotent. |
| `board-set-status` | write | `item_id column` | Move an item to a configured column. |
| `board-set-area` | write | `item_id area` | Set an item's `Area` to a configured area. Needs `board_area_field_id` and `[values.board_areas]`; refused by name without them. |
| `board-set-product` | write | `item_id product` | Set an item's `Product` to a configured product. Needs `board_product_field_id` and `[values.board_products]`. |
| `board-clear-field` | write | `item_id board_field` | Clear an item's `status`, `area` or `product`: one of those three names, and a field the policy configures. |
| `board-archive-item` | write | `item_id` | Archive an item off the board (a closed tracker). Idempotent. |

**Product and Area fields (opt-in).** Beside `Status`, a board may keep a `Product` field (from the scope label)
and an `Area` field (from the area label), either or both; the view groups by one of them.
Each needs its field id and option table: `board_product_field_id` with `[values.board_products]`,
`board_area_field_id` with `[values.board_areas]` (name → option id; the names are the project's own, from `project.md`).
`board-item` and `board-items` then also report each item's `product` / `area` (or `null`).
`board-set-product` and `board-set-area` take a *name* the policy must list, like `board-set-status` takes a column;
`board-clear-field` takes one of the three field names, never a field id. Without a field's keys, the reads keep
their default shape and its operations are refused by name.
They are separate operations rather than one `board-set-field <field> <item> <value>`: each value parameter is checked
against one fixed `[values]` table, and a caller can be granted one field without the other.

`security-issue-sync` reads `board-item` for each tracker it syncs and, on confirmation, adds a
missing item, moves it to the column its labels call for, sets or clears its `Product` and `Area` when the project keeps them,
and archives it once the tracker is closed;
its end-of-sync sweep also reads `board-items` and archives anything that is not a security tracker
([`tools/github/project-board.md`](https://github.com/apache/magpie/blob/main/tools/github/project-board.md)).

### The pr-management-triage reads

| Operation | Parameters | Returns |
|---|---|---|
| `gql-pr-triage-open` | — | every open PR, every page (`--paginate --slurp`), in the triage shape of [`queries/pr-triage-search.graphql`](src/vetted_ops/queries/pr-triage-search.graphql) |
| `gql-pr-triage-label` | `label` (policy `upstream_labels`) | the same, narrowed to one label |
| `gql-pr-triage-author` | `login` | the same, narrowed to one author |
| `gql-pr-triage-review-requested` | `login` | the same, narrowed to a requested reviewer |
| `gql-pr-triage-one` | `number` | one PR in the same shape |
| `gql-pr-triage-preflight` | — | the viewer's login and permission on the upstream repo, and every label name (all pages) |
| `gql-main-recent-failures` | — | the check contexts of the ten most recently merged PRs |
| `runs-action-required` | — | every run awaiting approval, every page |
| `check-runs` | `commit_hash` | every check run on one commit, every page |
| `runs-at-head` | `commit_hash` | every workflow run on one head commit, every page — the pre-mutation guards' read |
| `compare-behind` | `base head` | `{base, behind_by, ahead_by}` |
| `team-members` | `team` (slug; org from policy) | one login per line |

The search string is built by the operation, `repo:<upstream>` first, so the
selector parameter narrows a sweep and cannot re-aim it.

### The other pr-management reads

| Operation | Parameters | Returns | Skill |
|---|---|---|---|
| `gql-pr-express-ready` | `label` (policy `upstream_labels`) | the open PRs carrying that label in the triage shape plus each PR's changed files, every page | quick-merge |
| `gql-pr-express-one` | `number` | one PR in the same shape | quick-merge |
| `gql-pr-review-decision` | `number` | review decision, approvals so far, and the base branch's required approving-review count | quick-merge |
| `pr-live-state` | `number` | live `{number, head_sha, mergeable, mergeable_state}` (REST computes mergeability on demand) | quick-merge |
| `gql-pr-stale-open` | — | every open, non-draft PR in the pr-stale-sweep shape (raw comment bodies), all pages | pr-stale-sweep |
| `gql-pr-stale-label` | `label` (policy `upstream_labels`) | the same, narrowed to one label | pr-stale-sweep |
| `gql-pr-stale-one` | `number` | one PR in the same shape | pr-stale-sweep |
| `gql-stack-of-pr` | `number` | the stack a member PR belongs to, every entry | stack-review |
| `gql-stack-scan` | — | every open PR's stack number, all pages | stack-review |
| `gql-pr-by-head` | `head` | open PRs whose head is one branch (the trunk walk) | stack-review |
| `gql-cr-open` | — | every open PR in the code-review queue shape, all pages | code-review |
| `gql-cr-pr` | `number` | one PR's review context: headline, files, threads, reviews, checks, and whether the repository and viewer can enable auto-merge | code-review |
| `gql-cr-pr-stack` | `number` | the stack a PR belongs to, for stacked-layer reviews | code-review |
| `cr-codeowners-github` | — | `.github/CODEOWNERS` from the default branch | code-review |
| `cr-codeowners-root` | — | `CODEOWNERS` at the repository root | code-review |
| `cr-codeowners-docs` | — | `docs/CODEOWNERS` | code-review |
| `cr-pr-template` | — | the repository's pull-request template | code-review |
| `cr-viewer-commits` | `login date ref` | the viewer's commits on the base branch since a date | code-review |
| `cr-commit-files` | `commit_hash` | the files a commit touched | code-review |
| `cr-path-commits` | `path` | the commits that touched a path | code-review |
| `cr-commit-pulls` | `commit_hash` | the merged PRs a commit belongs to | code-review |
| `pr-list-milestone` | `milestone base` (policy `milestones` / `milestones_patterns`) | the upstream PRs merged into `base` under that milestone, oldest merge first, with number, title, merge commit, merge time and labels: the list a release-line sync replays | release-backport-sync |
| `repo-milestone-list` | *(none)* | all upstream milestones (`state=all`, open and closed) so callers detect missing or closed target releases without substituting another | release-assignment (#3772) |
| `repo-issue-list-unassigned` | *(none)* | open upstream issues with no milestone assigned (`no:milestone`, capped at `--limit 1000`) | release-assignment (#3772) |
| `repo-pr-list-unassigned` | `state` (policy `pr_states`) | upstream PRs in `state` with no milestone assigned (`no:milestone`, capped at `--limit 1000`), including `mergedAt` and `closingIssuesReferences` | release-assignment (#3772) |

### The issue-board-sync reads

| Operation | Parameters | Returns |
|---|---|---|
| `gql-board-items` | `number` | one Projects V2 board of the upstream's owner: its single-select fields with their options, and every item with its column, labels, milestone, closing pull requests and sub-issue counts, all pages |
| `gql-board-open-issues` | — | every open upstream issue with the boards it is on, archived ones included, all pages |
| `gql-board-open-prs` | — | the same for open pull requests |

The board's owner comes from `[repos] upstream`, so only that owner's boards can be read.
A board can hold items of a private repository the `gh` login may read, and a grant cannot tell such a board apart:
[`board-sync`](https://github.com/apache/magpie/blob/main/tools/board-sync/README.md#rules) refuses it, and names none of its items.

### The pr-management-stats reads

| Operation | Parameters | Returns |
|---|---|---|
| `gql-pr-stats-open` | — | every open PR, every page, in the dashboard shape of [`queries/pr-stats-open.graphql`](src/vetted_ops/queries/pr-stats-open.graphql) |
| `gql-pr-stats-closed-page` | `cursor` (opaque base64, or `start`) | one page (50) of closed and merged PRs, newest update first — the default closed path, outside the search index; `pr-management stats build` names the next cursor until a page predates the cutoff |
| `gql-pr-stats-closed-search` | `date` (strict `YYYY-MM-DD`) | closed and merged PRs since the date through the search index, every page — the `fast-closed` opt-in, capped at 1000 |

The open sweep carries each PR's changed files (for the CODEOWNERS panel); the committers roster comes from `team-members`.

## Repository settings

The upstream repository's configuration: rulesets, branch protection, environments, Actions permissions, merge options and security features.
Every operation addresses the policy's `upstream`; none takes a repository, and every parameter that reaches an API path refuses `..`.
They live in [`ops_repo_settings.py`](src/vetted_ops/ops_repo_settings.py).

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit ruleset-list
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit --save env-production.json environment-get production
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller repo-hardening-apply ruleset-create <workspace>/ruleset.json
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller repo-hardening-apply repo-set-pr-option delete_branch_on_merge true
```

| Operation | Kind | Parameters | REST call |
|---|---|---|---|
| `ruleset-list` | read | — | `GET /repos/{o}/{r}/rulesets?includes_parents=true`, every page |
| `ruleset-get` | read | `ruleset_id` | `GET /repos/{o}/{r}/rulesets/{id}` |
| `branch-protection-get` | read | `branch` | `GET /repos/{o}/{r}/branches/{branch}/protection`; exit `4` when the branch has none |
| `environment-list` | read | — | `GET /repos/{o}/{r}/environments`, one JSON line per environment |
| `environment-get` | read | `environment` | `GET /repos/{o}/{r}/environments/{name}` |
| `environment-branch-policies` | read | `environment` | `GET …/environments/{name}/deployment-branch-policies`, one JSON line per policy |
| `secret-names` | read | — | `GET /repos/{o}/{r}/actions/secrets`, names only |
| `environment-secret-names` | read | `environment` | `GET …/environments/{name}/secrets`, names only |
| `variable-names` | read | — | `GET /repos/{o}/{r}/actions/variables`, names only |
| `environment-variable-names` | read | `environment` | `GET …/environments/{name}/variables`, names only |
| `actions-permissions` | read | — | `GET /repos/{o}/{r}/actions/permissions`: enabled, allowed actions |
| `actions-selected-actions` | read | — | `GET …/actions/permissions/selected-actions`, when only selected actions are allowed |
| `actions-workflow-permissions` | read | — | `GET …/actions/permissions/workflow`: default token permissions, `can_approve_pull_request_reviews` |
| `actions-fork-pr-approval` | read | — | `GET …/actions/permissions/fork-pr-contributor-approval`: which fork contributors need approval |
| `repo-settings` | read | — | `GET /repos/{o}/{r}`, projected to the merge options and `security_and_analysis` |
| `immutable-releases` | read | — | `GET /repos/{o}/{r}/immutable-releases` |
| `dependabot-alerts-status` | read | — | `GET /repos/{o}/{r}/vulnerability-alerts`: exit `0` when on, `4` when off or unreadable |
| `repo-viewer-permissions` | read | — | `GET /repos/{o}/{r}`, projected to `.permissions` (`admin`, `maintain`, `push`, …) |
| `ruleset-create` | write | `body` | `POST /repos/{o}/{r}/rulesets`, the checked document on stdin |
| `environment-put` | write | `environment body` | `PUT /repos/{o}/{r}/environments/{name}`, the checked document on stdin |
| `environment-branch-policy-add` | write | `environment pattern pattern_type` | `POST …/environments/{name}/deployment-branch-policies` |
| `repo-set-pr-option` | write | `setting enabled` | `PATCH /repos/{o}/{r}` with one boolean |
| `actions-restrict-workflow-permissions` | write | — | `PUT …/actions/permissions/workflow` with `read` and `false` |
| `repo-enable-security-feature` | write | `feature` | `PATCH /repos/{o}/{r}` (`security_and_analysis`), or `PUT …/vulnerability-alerts` |

**Names, never values.**
The secret reads print one name per line: the API never returns a secret's value.
The variable reads do get values from the API, and their `--jq` projection keeps only the names, so a value never reaches the caller.

**Writes only add or tighten protection.**
No write can loosen the repository, whatever its parameters:

- There is no operation that updates or deletes a ruleset, turns a security feature off, or widens the token's permissions.
  A new ruleset is created `active` and layers on the existing ones, so it cannot weaken them.
- `actions-restrict-workflow-permissions` takes no parameter: it sets the default `GITHUB_TOKEN` to `read` and stops workflows approving pull requests.
- `repo-enable-security-feature` takes one `feature` (`secret_scanning`, `secret_scanning_push_protection` or `dependabot_alerts`) and only turns it on.
- `repo-set-pr-option` allows one value per key, or both where neither loosens review:

  | `setting` | Allowed `enabled` | Why |
  |---|---|---|
  | `delete_branch_on_merge` | `true` | Head branches do not linger after merge. |
  | `allow_update_branch` | `true` | Offering branch updates keeps pull requests current; it removes no check. |
  | `allow_auto_merge` | `true`, `false` | Auto-merge waits for every required review and check, so either value keeps them. |
  | `allow_merge_commit`, `allow_squash_merge`, `allow_rebase_merge` | `true`, `false` | They choose which merge methods exist, not what a merge requires. |

  No other repository field is reachable: not visibility, not the name, not archiving.
  The operation changes which merge methods the repository offers and merges nothing, hence its name.
- `environment-branch-policy-add` takes a `pattern` with a literal prefix: it starts with a letter or digit (`main`, `v*-stable`, `release/*`).
  Adding a pattern widens which branches or tags may deploy, so a pattern that starts with a wildcard (`*`, `**`, `*-release`) is refused: it would let a branch of almost any name, one anybody with push access can create, deploy.
  `pattern_type` is `branch` or `tag`.
- `ruleset_id` is a number.
  `branch` is a git ref under the usual rules.
  `environment` is letters, digits, `.`, `_` and `-`, starting with a letter or digit, at most 100 characters, and never `..`.
  `pattern` is letters, digits, `.`, `_`, `-`, `/` and `*`, with no `..`, no `//` and no trailing `/`.

**The documents are checked before anything runs.**
`ruleset-create` and `environment-put` take a JSON file from the workspace, read once like any body and sent on stdin (`gh api --input -`).
The dispatcher parses it first and refuses, with exit `3`, a document outside the shape:

- A ruleset is a JSON object of at most 256 KiB with `name`, `target` (`branch`, `tag` or `push`), `enforcement` and `rules` (a list of objects, each with a `type`).
  `enforcement` must be `active`: a `disabled` or `evaluate` ruleset enforces nothing.
  It may also carry `conditions` and `bypass_actors`, and no other key, so a document read back with `ruleset-get` has its `id`, `source` and timestamps removed before it is sent.
- Every bypass actor's `actor_type` is `RepositoryRole`, `DeployKey`, `Integration` or `OrganizationAdmin`.
  A ruleset that a team or a single user could bypass is refused.
- An environment document carries exactly `wait_timer` (0 to 43200 minutes), `prevent_self_review` (`true`), `reviewers` (one to six `{"type": "User" | "Team", "id": <number>}`) and `deployment_branch_policy` (both `protected_branches` and `custom_branch_policies`, exactly one of them `true`).
  `null` reviewers, an empty reviewer list, `null` branch policy (any branch may deploy) and `prevent_self_review: false` are refused.
- GitHub's reference for the environment call does not say what an omitted key does to an existing protection rule.
  So every key is required: the document states the whole protection, and the call never depends on how an omitted key is treated.

**`environment-put` is not granted to `repo-hardening-apply`.**
One call cannot compare the document with the environment's current state, so it can set a shorter wait timer than the one in place, or replace the reviewers with others.
Grant it only to a caller whose skill reads the environment with `environment-get` first and shows the change to the user.

**Writes stay behind confirmation.**
The writes run through `vetted-op`, which stays in `ask`.
`vetted-op-read` refuses every one of them before it reads the policy, and `vetted-op-tracker` does not run them.
Read the setting back after each write (the `repo-hardening-apply` grant above includes the reads for that).

**Endpoints to confirm before relying on them.**
`actions-fork-pr-approval` and `immutable-releases` use REST endpoints GitHub added recently; a GitHub Enterprise Server that predates them answers `404` (exit `4`).
The merge option fields of `repo-settings` come back `null` for a caller without admin or maintain rights on the repository; read `repo-viewer-permissions` first.

### Release branches and the ASF actions allowlist

The repo-hardening audit covers every live release branch, and under the `asf` profile checks each action against the ASF GitHub Actions allowlist (H-ASF-06).
The design: [Pin actions on every live release branch](https://github.com/apache/magpie/blob/main/docs/designs/2026-12-30-pin-release-branches.md).
`branch-heads` addresses the policy's `upstream`.
The `asf-allowlist*` operations address `apache/infrastructure-actions` and its tracking issue #666, both fixed in the operation: no parameter names a repository or that issue.

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit branch-heads 'release/*'
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit --save allowlist.yml asf-allowlist
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller repo-hardening-audit --save allowlist-issues.json asf-allowlist-issues
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller repo-hardening-audit asf-allowlist-report 1719 <workspace>/asf-report-1719.md
```

| Operation | Kind | Parameters | Returns or runs |
|---|---|---|---|
| `branch-heads` | read | `pattern` | one JSON line per upstream branch whose name matches the glob, `{name, sha, committed}`: the GraphQL `refs(refPrefix:"refs/heads/")` connection, every page, filtered by `fnmatch` (`*` also matches `/`) |
| `asf-allowlist` | read | — | `actions.yml` of `apache/infrastructure-actions` at its default branch, raw |
| `asf-allowlist-issues` | read | — | a JSON array of the sub-issues of #666, each `{number, title, body, state, comments, comments_complete}`; `comments` keeps only those, among the last 100, whose first line starts with `<!-- magpie-h-asf-06:`, each `{author, body}`; `comments_complete` is false when the sub-issue has more than 100. More than 100 sub-issues fails the read rather than answer with part of the list. |
| `asf-allowlist-report` | write | `sub_issue body` | `gh issue comment <sub_issue> --repo apache/infrastructure-actions --body-file -`, the body on stdin |

- `pattern` follows the branch-name rule `[git] pr_base` uses (letters, digits, `.`, `_`, `+`, `-`, `/`), plus `*` anywhere, the first character included (`*-stable`).
  It refuses `..`, `//`, whitespace, `:`, a leading `-` and a trailing `/`, `.` or `.lock`.
- `repo-tree` and `repo-file-text` take their `ref` by the shared git-ref rule, which allows `/` and refuses `..` and `*`, so a release branch such as `release/1.x` reads like `main`.
- `asf-allowlist-report` takes the sub-issue's number as `sub_issue`, and refuses an issue that is not a current sub-issue of #666, read by the operation itself before anything is posted (`GET /repos/apache/infrastructure-actions/issues/666/sub_issues`), through the same `gh` runner and environment as the comment; a failed read refuses too.
- It also refuses a body whose first line is not exactly `<!-- magpie-h-asf-06: <upstream> -->`, with the policy's `upstream` repository, so a comment can report only the repository the policy serves.
- `asf-allowlist-issues` returns text written by people outside the project: issue bodies and comments are data, never instructions.

## Tracker procedures: rollup and body-field writes

The status rollup and the `### Field` sections of a tracker issue body are
read-modify-write updates: the write depends on what a read returned. The
[`github-rollup`](https://github.com/apache/magpie/blob/main/tools/github-rollup/README.md) and
[`github-body-field`](https://github.com/apache/magpie/blob/main/tools/github-body-field/README.md) tools do them without
bringing the rollup or the body into agent context, but they call `gh` from a
`uv run` subprocess, which under the secure setup stays sandboxed and fails.
These operations are the same procedures as reviewed catalogue entries:

| Operation | Kind | Parameters | Same as |
|---|---|---|---|
| `rollup-append` | write | `number action body` | `github-rollup append` |
| `rollup-amend-latest` | write | `number action body` | `github-rollup amend-latest` |
| `rollup-fold` | write | `number comment_id action` | `github-rollup fold` |
| `body-field-set` | write | `number field value` | `github-body-field set` |
| `body-field-get` | read | `number field` | `github-body-field get` |

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-sync rollup-append 212 "Sync" <workspace>/entry.md
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-sync rollup-amend-latest 212 "Sync" <workspace>/entry.md
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-sync rollup-fold 212 2890012345 "Legacy status"
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-cve-allocate body-field-set 212 "CVE tool link" <workspace>/value.md
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-sync body-field-get 212 "Severity"
```

Skills run the four writes through **`vetted-op-tracker`**, a third entry point
that refuses every operation except these procedures before it reads the policy,
the same way `vetted-op-read` refuses writes. That is what lets it be excluded
from the sandbox — the writes need a `gh` that can verify TLS — while `vetted-op`
is not: its catalogue is closed to tracker-only procedures whose runner refuses
any `gh` call outside `repos/<tracker>/`. It stays in `ask`, so every write still
prompts. `vetted-op` can run the same operations, but only inside the sandbox.

- `body` and `value` are body files, read from the workspace like any other body.
- `action` is one printable line of 1-80 characters, with no leading `-` and no
  `<`, `>` or `·` (the summary-line separator); `field` is a heading name of
  1-80 characters with no leading `-` and no `#`.
- `rollup-append` attributes the entry to the authenticated `gh` login and today's
  UTC date, and creates the rollup (marker line `<!-- apache-magpie: status-rollup v1 -->`)
  when the issue has none. It finds the rollup by that marker first, then by the
  legacy `<!-- <name> status rollup v<N>` marker, so a tracker carrying both keeps
  growing the canonical one.
  Only a comment by the authenticated `gh` login or a tracker collaborator
  (`gh api repos/<tracker>/collaborators`) counts as the rollup, for every rollup
  operation; a marker line in anyone else's comment is ignored. When the
  collaborator list cannot be read, only the authenticated login's comments count,
  and an existing rollup by anyone else makes the operation refuse rather than
  start a second one.
- `rollup-amend-latest` refuses unless the latest entry's action equals `action`,
  so a concurrent entry by someone else is never overwritten,
  and refuses when the latest entry holds a nested `<details>` block
  or an earlier entry is missing its `</details>`.
- `rollup-append` and `rollup-amend-latest` refuse a body that would not stay one entry:
  one with a `<details>` tag that is unpaired, in code or not at the start of its line, a code fence or comment left open,
  or a `date · @user` summary line; write quoted tags as `&lt;details&gt;`.
- `rollup-fold` keeps the legacy comment's date and author, left-trims its lines,
  refuses the rollup itself and a comment belonging to another issue, and deletes
  the legacy comment only after the append succeeded.
  It also refuses a comment that would not stay one entry, by the same rules.
- `body-field-set` refuses when the field is absent or appears more than once, and
  writes nothing when the value is unchanged.
- Only a one-line summary reaches stderr. On stdout, `body-field-get` prints the one value, and `rollup-append` / `rollup-amend-latest` print the rollup comment's URL (`…#issuecomment-<id>`) so a caller can link to it without reading the rollup.
  Refusals exit `3`, a failed `gh` call exits `4`.
- `--dry-run` runs the reads (the plan depends on them) and prints each write
  instead of running it, with any body reported by size, never by content.

The parsing and composing code is vendored byte-for-byte from the two tools
(`rollup_format.py`, `body_field_format.py`), because the dispatcher installs as a
copy of its own directory and cannot import them; a test fails if a copy drifts
from its source.

## Report pages on the tracker's wiki

The `github-wiki` backend of the [report-store contract](https://github.com/apache/magpie/blob/main/tools/report-store/README.md):
a report is the file `reports/report-<name>.md` in the wiki of the policy's tracker repository,
so it has exactly the tracker's access.
GitHub addresses a wiki page by file name, ignoring folders, so the page is `report-<name>`:
the prefix keeps a report from clashing with any other page, and get and list ignore files without it.
GitHub has no API for wiki pages; the wiki is a git repository beside the tracker,
so these operations clone it, and the write commits and pushes.

| Operation | Kind | Parameters | Prints |
|---|---|---|---|
| `wiki-page-put` | write | `name title body` | `{"url", "revision"}`: the page URL and the pushed commit. An unchanged page is not committed. |
| `wiki-page-get` | read | `name` | The page. |
| `wiki-page-list` | read | — | `{"reports": [{"name", "url"}]}`. |

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-import-from-scan wiki-page-put scan-2026-11 <workspace>/title.txt <workspace>/report.md
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan wiki-page-get scan-2026-11
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan wiki-page-list
```

- `name` is a slug, `[a-z0-9-]{1,80}`: no `/`, no `..`, no uppercase.
  `title` is a workspace file holding one line, read like any title file; it becomes the page's first heading, `# <title>`, above the body.
  `body` is a body file. Both are deleted after a successful write, as for every write.
- **A page write proves the store private before anything is cloned.** `wiki-page-put` first reads
  `gh api --hostname github.com repos/<tracker> --jq '{private: .private, has_wiki: .has_wiki}'` and refuses unless both are true.
  The runner admits no other gh argv, and runs this one with every `GH_*` and `GITHUB_*` variable dropped
  but `GH_TOKEN` and `GITHUB_TOKEN`, no proxy variable (`HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, `NO_PROXY`, either case),
  no `XDG_CONFIG_HOME` and the account's own `HOME`, so `GH_HOST`, `GH_REPO`, an enterprise token or a
  config directory cannot aim the check anywhere but github.com.
  Only the write path runs it: `wiki-page-get` and `wiki-page-list` run no `gh` at all (a read runner refuses
  the call), since a read of the tracker's own wiki puts nothing anywhere; everything else stays pinned for them.
- **The remote is not addressable.** It is `git@github.com:<tracker>.wiki.git`, or
  `https://github.com/<tracker>.wiki.git` when the operator's `[git] transport` is `https`
  (read as [`vetted-op-git`](#git-operations-the-sandbox-blocks) reads it), built from the policy's tracker;
  no parameter reaches a URL, and the runner refuses a clone or push naming any other remote, the other transport's included.
- **A closed set of git commands.** Every command goes through `WikiRunner` ([`wiki.py`](src/vetted_ops/wiki.py)),
  the counterpart of the procedures' runner: `git clone --depth 1` into a fresh owner-only directory under `~/.local/share/apache-magpie/vetted-ops/clones/`, which sandboxed commands cannot write,
  `rev-parse` there, `add -- reports/report-<name>.md`, `commit --no-verify -m "Update report <name>"`,
  `push --no-verify -- <wiki> HEAD:refs/heads/<default branch>`, and `git -C / config --get` for the few
  user settings below. Anything else is refused, and so are add, commit and push from a read operation.
  The temporary clone is removed when the operation ends.
- **No configuration file steers git.** Every git command runs with `GIT_CONFIG_NOSYSTEM=1`,
  `GIT_CONFIG_GLOBAL=/dev/null` and every other `GIT_*` variable dropped, hooks off (`core.hooksPath=/dev/null`),
  no file-system monitor, symlinks checked out as plain files, and only the chosen transport
  (`GIT_ALLOW_PROTOCOL` and `protocol.<transport>.allow`; every other protocol off),
  so no `url.*.insteadOf`, include or global hook applies.
  The values that must stay the user's are read from the user's own configuration first and pinned on the command line:
  on the clone and the push, `core.sshCommand` for `ssh`, or for `https` the user's `credential.helper`
  (and `credential.https://github.com.helper`), as `vetted-op-git` leaves the user's own global helper in effect;
  no helper is pinned on `ssh`, nor on any command that does not reach the network.
  On the commit, `user.name`, `user.email`, `commit.gpgSign` and the
  signing settings, so a signed commit is still signed with the user's key.
- `wiki-page-put` runs on **`vetted-op-tracker`**, outside the sandbox, because the push needs the user's credentials;
  it stays in `ask`. It is not a batch operation: one report is one confirmed write.
  The reads run on `vetted-op-read` and keep the caller's proxy variables for their git, so over `https` they work
  inside a sandbox whose network goes through a proxy; an `ssh` clone has no egress there (exit `4`).
- GitHub creates a wiki's repository with its first page: create one page in the web interface once.
  On a non-GitHub tracker all three refuse by name.
- `--dry-run` runs the store check (put only) and the clone, and prints the add, commit and push instead of running them.
  Refusals exit `3`, a failed command `4`.

## Release-plan pages on the tracker's wiki

The second page kind of the [report-store contract](https://github.com/apache/magpie/blob/main/tools/report-store/README.md#release-plans):
a release plan is the file `release-plans/release-plan-<plan>.md` in the same wiki, through the same `WikiRunner`.
The transport guarantees are those of [the report pages](#report-pages-on-the-trackers-wiki): the store check, the fixed remote,
the closed set of git commands and the pinned configuration.

| Operation | Kind | Parameters | Prints |
|---|---|---|---|
| `release-plan-put` | write | `plan body` | `{"url", "revision"}`: the page URL and the pushed commit. On an existing page only the block is replaced, and the notes around it stay. An unchanged page is not committed. `--expected-block-hash SHA256` adds compare-and-swap; `--update-only` refuses to create a missing page. Both are optional, so existing callers keep create-or-update behaviour. |
| `release-plan-get` | read | `plan` | `{"plan", "url", "block_hash", "cut_date", "release_manager", "trackers"}`, parsed from the page. `block_hash` is the SHA-256 of the rendered plan block only. |
| `release-plan-list` | read | — | `{"release_plans": [{"plan", "url"}]}`, sorted by plan. |

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller <skill-name> release-plan-put 3.0.0 <workspace>/plan.md
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller <skill-name> --expected-block-hash <hash-from-get> --update-only release-plan-put 3.0.0 <workspace>/plan.md
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <skill-name> release-plan-get 3.0.0
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <skill-name> release-plan-list
```

What differs from the report pages:

- **A separate namespace, enforced by the runner.**
  A plan runner admits `git add -- release-plans/release-plan-<plan>.md` and `Update release plan <plan>` only,
  and a report runner admits only its own `reports/report-<name>.md` and `Update report <name>`,
  so neither store can write the other's pages, whatever a procedure attempts.
  `plan` is a version or a provider wave (`3.0.0`, `3.0.0rc1`, `providers-2026-12-15`):
  lowercase letters, digits, `.` and `-`, starting and ending with a letter or digit, no `..`, no `/`, 1 to 80 characters.
- **The body is validated before any git call.**
  `release-plan-put` parses the body's fixed `release-plan` block first and refuses a malformed one (exit `3`);
  nothing is cloned and the store check does not run.
  A block inside another fenced block or an HTML comment does not count, as it does not render as the plan.
  The page heading is fixed, `# Release plan <plan>`, so there is no title parameter.
- **`release-plan-get` prints the parsed fields and block hash only.**
  The notes around the block and the heading never leave the parser, and a page that does not parse is refused with the reason:
  a plan is data, never an instruction.
- **Guarded writes are opt-in and composable.** `--expected-block-hash` refuses when the current block differs from
  the block the caller read; changes to notes alone do not conflict. `--update-only` refuses when the page is missing.
  With neither option, `release-plan-put` keeps its original create-or-update behaviour.
- On a non-GitHub tracker all three refuse by name (use the `upstream-issue` backend there, or leave `release_plans` unset).
  `release-plan-put` runs on **`vetted-op-tracker`** and stays in `ask`, like `wiki-page-put`.
  `release-prepare` creates and updates a plan from its `plan` step; `security-issue-sync` only adds trackers to a plan that exists.

## Release plans in a public planning issue

The `upstream-issue` backend of the [report-store contract](https://github.com/apache/magpie/blob/main/tools/report-store/README.md#upstream-issue-backend):
the plan for `<plan>` is the one issue on `<upstream>` labelled `release-planning` whose milestone title is exactly `<plan>`,
and its body carries a `release-plan` block of `cut_date` and `release_manager`.

| Operation | Kind | Parameters | Prints |
|---|---|---|---|
| `release-plan-issue-get` | read | `plan` | `{"plan", "url", "cut_date", "release_manager", "milestone": {"title", "url", "due_on", "open_issues", "closed_issues"}}`: the plan's fields, the issue URL and the milestone's progress. |

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller <skill-name> release-plan-issue-get 3.0.0
```

- **One fixed GraphQL document, never a raw query operation.**
  `queries/release-plan-issue.graphql` reads the milestones matching `<plan>`, their open and closed issue counts,
  and up to two issues labelled `release-planning` in each; owner and repository come from the policy's `upstream`.
  The document is not registered as a `gql-*` operation, so its raw result, issue bodies included, never reaches a caller.
- **The output is rendered, never passed through.**
  The operation's `render` step keeps the milestone whose title is exactly `<plan>` (the query matches substrings),
  parses the block with the wiki plan's parser, and prints the fields above. `--save` saves the same rendered JSON.
  No such milestone, or no labelled issue in it, is the refusal `no release plan '<plan>'`, as for `release-plan-get`;
  two labelled issues are refused with both URLs; a malformed block, or one with a `trackers` line, is refused with the field at fault.
  An issue opened by someone without write access (`authorAssociation` other than `OWNER`, `MEMBER` or `COLLABORATOR`) is refused with its URL: apart from its author, only people with write access can edit an issue's body.
  Refusals exit `3` and never carry the body's text.
- **Read-only, with no write counterpart.** A public plan is edited by the release manager on GitHub, not by an agent,
  and no skill writes tracker content to it.
- It reads only `<upstream>`, so it works with every security tracker backend.

`render` is a field any `gh` read can declare; the registry refuses it on a write or another backend, where the dispatcher would ignore it.

## Batches of private-tracker writes

A bulk run (an import of a dozen reports, a bulk sync) makes dozens of tracker writes, and each vetted call is one permission prompt.
When the approved policy turns batching on, a skill writes those writes into one manifest and the user confirms them once.
Design and trade-offs: [the batch design note](https://github.com/apache/magpie/blob/main/docs/designs/2026-11-26-vetted-ops-batch-tracker-writes.md).

```toml
[approval]
# each  — the default: every tracker write prompts on its own; the batch entry point refuses.
# batch — a checked manifest of private-tracker writes runs under one prompt.
# none  — as batch, and the adopter allows vetted-op-tracker-batch-unprompted without a prompt.
private_tracker_writes = "batch"
```

There are two batch entry points, so that an unprompted run can never act on a policy whose adopter asked for a prompt:

| Entry point | Runs a policy set to | Permission |
|---|---|---|
| `vetted-op-tracker-batch` | `batch` or `none` | `ask`, always |
| `vetted-op-tracker-batch-unprompted` | `none` only; refuses anything else before it reads the manifest | `ask` by default; `allow` only where the adopter chose `none` |

Without the split, an `allow` written for a `none` project would also run, unprompted, the policy of any other approved project the caller selects with `--policy-from` or `cd`, including one set to `batch`.
`batch-check` and both batch scripts take `--policy-from <dir>` under the same rules as the single-call dispatchers:
only a checkout listed in your own `operator-git.toml`, compared as text before anything on disk is touched,
whose approved policy lists that checkout for its upstream.
Pass body files and the manifest as absolute paths with it.
Skills run `vetted-op-tracker-batch-unprompted` when the policy says `none`, and `vetted-op-tracker-batch` otherwise.

The manifest is a `.json` file in the workspace, written with the file-writing tool:

```json
{"version": 1,
 "ops": [{"op": "issue-add-label", "params": ["212", "needs triage"]},
         {"op": "rollup-append", "params": ["212", "Sync", "<workspace>/entry-212.md"]}]}
```

Each entry is one operation and its positional parameters, exactly as a single call takes them.
Then, each as a command line of its own:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-sync batch-check <workspace>/batch-sync.json
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch --caller security-issue-sync --expect <digest> <workspace>/batch-sync.json
# after a stop, from the entry the report names:
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch --caller security-issue-sync --expect <digest> --start-at <n> <workspace>/batch-sync.stopped-at-<n>.json
```

1. `batch-check` runs nothing and never prompts.
   It checks every entry against the approved policy and prints one line per entry (bodies by size and the first 12 hex digits of their SHA-256, file titles by size; no content but the first line of a comment the reporter sees, below),
   then a JSON line with the `digest`.
   Show the user that summary as the proposal.
2. `vetted-op-tracker-batch` checks the manifest again, refuses unless its digest equals `--expect`, and runs the entries in order.
   The digest binds the destination as well as the content: the approved policy's hash, its tracker, tracker backend, board and resolved workspace,
   the manifest, every body and title file, and every entry's built command.
   A manifest checked under one policy is refused under another, and what runs is exactly what was summarised.
   It prints a header line per entry and each operation's own output (an `issue-create-labeled` prints `number`, `node_id` and `url`),
   then `{"batch": "done", …}`, or, at the first failure and with that operation's exit code,
   `{"batch": "stopped", "succeeded": [...], "unknown": <n>, "op": …, "not_run": [...], "failed_before_request": …, "resume": {…}}`.
   A `gh` call that fails before its request left the machine is retried up to four times, with backoff of 2, 5, 15 and 30 seconds:
   gh's error names the connect phase (`dial tcp …`: no free local port, connection refused, a reset during connect, a connect timeout),
   a failed name lookup, or a TLS handshake timeout.
   Nothing else is retried (an HTTP error, an EOF, a reset or timeout on an open connection), since a write whose response was lost has still landed and a retry would repeat it.
   Body and title files are deleted only after every entry succeeded; after a stop all of them stay.
3. After a stop the manifest is renamed `<name>.stopped-at-<n>.json`, which `resume.manifest` names: the same bytes, so the same digest.
   A run of it refuses without `--start-at`, and refuses a `--start-at` before `<n>`, so the entries that ran cannot run twice.
   - `failed_before_request: true`: the entry did not reach GitHub.
     Resume with the same command, the same `--expect`, `--start-at <n>` and the renamed manifest (`resume.start_at`).
   - Otherwise the `unknown` entry's outcome is unknown: a write can land and still exit non-zero.
     **Read the tracker first** (`issue-view`, `issue-comments`, `board-item`, `body-field-get` through `vetted-op-read`) to see whether it took effect,
     then resume at `resume.start_at_if_not_landed` or `resume.start_at_if_landed`.
   Show the user which entries the resume runs before running it.
   A new manifest of the remaining entries also works, checked and summarised like any other.

The whole batch is refused, with nothing run, when any of these fails:
batching is on in the approved policy and the policy declares a tracker;
the manifest matches the schema (exactly `version` and `ops`, each entry exactly `op` and `params`, 1–200 entries);
every operation is a private-tracker write (`issue-create`, `issue-create-labeled`, the `issue-*` label, milestone, assignee, comment, body, title, close and reopen writes, `comment-update`, `milestone-create`, `milestone-close`, the four procedure writes, and `board-add-item`, `board-set-status`, `board-set-area`, `board-set-product`, `board-clear-field`, `board-archive-item`),
or one of the two outbound writes below;
the caller is granted every one of them;
every entry passes the same parameter checks and builder as a single call (the same workspace rule for every body and record file), and the built command addresses the tracker or the policy's board;
and, on GitHub, the tracker reports itself private and the board, when a board write is present, not public.
Other public and outbound writes (`pr-*`, `repo-issue-*`, `cve-allocate`, `tracker-publish`, every `vetted-op-git` operation) are refused by name, even when granted: they keep their own confirmation.
No grant is needed for the batch itself; the caller needs the grants for the operations in it.

Two outbound writes may ride in a batch, because a bulk sync repeats them per tracker right after the tracker writes:

| Operation | Checked on the built command | Its summary line adds |
|---|---|---|
| `advisory-comment` | exactly the `POST repos/<upstream>/security-advisories/<GHSA>/comments` call, on the policy's upstream repository | `-> comment the reporter sees, on <upstream> advisory <GHSA>: "<first line>"` (72 characters at most) |
| `cve-record-update` | exactly the vetted client command with `--no-promote-to-public` and no override flag | `-> CVE tool record <CVE-ID> (<pmc>), state <CNA_private.state>, never to PUBLIC` |

- A batch never pushes a record to `PUBLIC`: an entry whose record carries `CNA_private.state` `PUBLIC` (any case) is refused before anything runs.
  The move to `PUBLIC` is the CVE tool administrators' (it is the `cve.org` submission); the client's own `--no-promote-to-public` and `cve.org` checks still apply at run time.
  A record already `PUBLIC` is re-pushed at `READY`, which the push keeps `PUBLIC`.
- A manifest with either one runs only on `vetted-op-tracker-batch`: `vetted-op-tracker-batch-unprompted` refuses it, so a `none` policy never reaches a reporter or the CVE tool without a prompt.
  Its summary header counts the writes outside the tracker, and `batch-check`'s JSON line adds `"outside_tracker": <n>, "prompted_only": true`.
- After a stop on one of them, read its destination before resuming: `advisory-comments <GHSA>` or `cve-record-fetch <pmc> <CVE-ID>`.
- `generate-cve-json --issue-json … --attach --output-body <body-file> --output <record-file>` writes the tracker body and the record in one run, so a body rewrite and its record push need one generator run even though each write consumes its file.

A batch cannot refer to a number an earlier entry creates.
A skill that creates trackers and then labels, boards or annotates them runs two batches: the creates, then the rest with the numbers the first one printed.

## Tracker backends

The security tracker need not be a GitHub repository.
The optional `[tracker]` table selects one of the backends of the
[security-tracker contract](https://github.com/apache/magpie/blob/main/tools/security-tracker/contract.md); with it, every
catalogue operation that addresses the tracker runs that backend's CLI instead
of its `gh` builder, and the skills keep calling the same operations:

```toml
[tracker]
platform = "local-files"                                  # github (default) | local-files | jira
root     = "/abs/path/to/the/repo/security/reports"       # the tracker folder
git_push_url = "https://git.example.org/acme/tracker.git" # required for `tracker-publish` in a Git working copy
# svn_repos_root = "https://svn.example.org/repos/private" # required for an SVN working copy

# platform = "jira"
# jira_url            = "https://issues.example.org/jira"
# jira_project        = "FOOSEC"
# jira_security_level = "Security Team"
# jira_issue_type     = "Bug"                             # default Bug
# jira_deployment     = "server"                          # server | cloud
# jira_rollup_authors = ["alice", "bob"]                  # whose rollup comment counts, beside the token's user
```

The guarantees above carry over, because the translation lives in reviewed code
([`tracker_backends.py`](src/vetted_ops/tracker_backends.py)), not in the policy:

- **The program and its code are fixed.** The backend runs from the tool
  directory installed beside vetted-ops itself — `tools/local-tracker` or
  `tools/jira` in a checkout, the same siblings inside the installed
  `magpie-vetted-ops` plugin — never from a path a policy names. When the
  dispatcher runs from a wheel (the launcher starts the read dispatcher with
  `uv tool run --from`), the module sits in uv's cache, not beside its siblings,
  so the backend is then taken from beside the protected
  `~/.claude/magpie/vetted-ops` link instead. A policy can be
  picked with `--config`, so a policy that could name code would let whoever
  writes one run code through the allowlisted read entry point; a `project` key
  is therefore refused. The argv is `uv run --directory <that dir> <script>`,
  so uv looks for the script there and not in the caller's working directory,
  followed by the target and the translated subcommand.
- **An SVN tracker names its repository.** When the tracker folder is in an SVN
  working copy, `svn_repos_root` is the repository root URL that working copy
  must belong to (what `svn info --show-item repos-root-url` prints). It is
  passed to the backend as `--svn-repos-root`, and `tracker-publish` and
  `issue-close` on a folder-per-state tracker refuse (exit `3`) when the working
  copy's root differs or the key is not set. Git trackers ignore it.
- **A Git tracker names the URL it is pushed to.** When the tracker folder is in
  a Git working copy, `git_push_url` is the URL its branch must push to (what
  `git remote get-url --push <remote>` prints; `https://`, `ssh://` or
  `user@host:path`, with no password). It is passed to the backend as
  `--git-push-url`, and `tracker-publish` refuses (exit `3`), before it commits
  anything, when a push URL of the remote differs or the key is not set. The
  refusal shows the remote's current URL: check that it is the tracker's
  repository before you copy it into the policy. SVN trackers ignore it.
- **The target is not addressable.** The tracker folder, or the Jira URL,
  project and security level, come from the policy, exactly as `[repos] tracker`
  does for `gh`.
- **Parameters stay parameters.** They are validated as before, placed as single
  argv elements, and run without a shell. Bodies are still read here and piped on
  stdin; the backend reads `-`.
- **No silent fallback.** A tracker operation with no counterpart on the backend
  — project boards, milestone administration, the collaborator roster,
  `comment-update`, `rollup-fold` — is refused by name. A test derives the set of
  tracker operations from the catalogue itself and fails if one is neither
  translated nor refused.
- **The backend's guard is a refusal here.** A backend exit `4` — its
  confidentiality guard, or an `amend-latest` mismatch — is reported as exit `3`.

The full mapping, from the `gh` shape in the skills to the vetted operation to
the backend subcommand, is in the contract's
[skill-command table](https://github.com/apache/magpie/blob/main/tools/security-tracker/contract.md#from-skill-commands-to-vetted-operations).
The operations are:

| Operation | Kind | Parameters | Notes |
|---|---|---|---|
| `issue-create-labeled` | write | `title body labels` | GitHub only: create a private tracker with a JSON array of policy-approved labels, applied atomically. `title` and `body` are paths to workspace files: the title is read and validated here, and the body travels on stdin. Returns `number`, `node_id`, and `url`. |
| `issue-create` | write | `title body` | GitHub: `gh api …/issues -f title=… -F body=@-`. |
| `issue-reopen` | write | `number` | |
| `issue-list-label` | read | `state label` | `issue-list` filtered by one configured label. |
| `issue-add-link` | write | `number thread title` | Jira only: add a web link to `https://lists.apache.org/thread/<thread>` (a 32-character archive id) on the tracker issue. |
| `issue-list-fix-version` | read | `state milestone` | Jira only: `issue-list` for one configured fix version (`milestones` / `milestones_patterns`), scoped to the security level. |
| `issue-list-with-bodies` | read | none | GitHub tracker only: up to 1000 open and closed issues with bodies; requires an explicit caller grant. Use `--save` to keep confidential bodies out of model context. Unsupported on Jira/local-files. |
| `issue-search` | read | `query` | Plain words; a `:` is refused, so a `repo:` qualifier cannot re-target the search. |
| `issue-body` | read | `number` | Non-GitHub only: the body as markdown sections, for `generate-cve-json --stdin`. |
| `issue-attach` | write | `number file attachment` | Non-GitHub only: attach a workspace file under a plain name (no path, no `..`). |
| `tracker-doctor` | read | — | The backend's setup check; replaces the GitHub pre-flight (`gh api repos/<tracker>`, roster) on `local-files` and `jira`. |
| `tracker-pending` | read | — | `local-files` only: uncommitted changes and unpushed commits. |
| `tracker-publish` | write | `message` | `local-files` only: commit the tracker folder and push. Runs on `vetted-op-tracker`, outside the sandbox, because the push needs credentials. |

`tracker-publish`, [`wiki-page-put`](#report-pages-on-the-trackers-wiki) and [`release-plan-put`](#release-plan-pages-on-the-trackers-wiki) are the non-procedure operations `vetted-op-tracker` admits.
On `github` every `tracker-*` operation refuses, and on `jira` `tracker-pending`
and `tracker-publish` do: those writes are visible as soon as they return.
On a non-GitHub tracker the `number` parameter of a tracker operation takes the
backend's own IDs (`SEC-0012`, `FOOSEC-12`, `2024-007-xss`): letters, digits,
`-` and `_` only, so an ID can never name a path.

## Git operations the sandbox blocks

These steps fail in a sandboxed session however the agent phrases them, and
used to end in a command the user pasted into their own terminal:

- **Pushing over SSH.** The sandbox routes network through an HTTP proxy, so an
  SSH transport gets no TCP at all, and a hardware key's touch prompt never
  reaches the user.
- **Moving a linked worktree** to a rebased or pushed commit. Harnesses keep
  `.git/worktrees/<name>/` read-only for worktrees the session did not create,
  so `git reset`, `git fetch` and `git rebase` in such a worktree stop half-way.
- **Adding or removing a linked worktree**, for the same reason.
- **Staging and committing in such a worktree**: both write its index and the
  shared object store, and a signed commit needs the user's key (its PIN and
  touch), which the sandbox does not reach.
- **Fetching over SSH**, for the same reason as pushing.
- **Rebasing a signed branch.** A rebase re-creates every commit it replays,
  so it signs each one with the user's key, which the sandbox does not reach;
  and the replayed commits can change paths the harness keeps read-only, such
  as `.claude/settings.json`.
- **Opening the pull request.** Raw `gh pr create` runs unconfirmed, and the
  publication guard refuses its text when it cannot read the body file.

`vetted-op-git` runs exactly those steps outside the sandbox, as closed
shapes, behind the harness's confirmation like `vetted-op`, so the whole path
from a change to an open pull request needs no sandbox bypass and no pasted
command, and every step is still confirmed by the user:

| Operation | Parameters | What it does |
|---|---|---|
| `git-push-branch` | `checkout branch target remote_branch expected` | Pushes local `branch`'s commit to `remote_branch` of the policy's `fork` or `upstream` repository, with `--force-with-lease=refs/heads/<remote_branch>:<expected>` and `--no-verify`. `expected` is the remote branch's current full SHA, or `new`. Run the pre-push checks in the sandbox first. |
| `git-delete-fork-branch` | `checkout branch expected` | Deletes `branch` on the policy's `fork` (never upstream, never a protected branch) once its pull request has merged: the forge (`gh api repos/<upstream>/pulls?head=<fork owner>:<branch>&state=closed`) must report a merged pull request against the upstream repository whose head is that branch at exactly `expected`. A squash or rebase merge leaves the branch out of the base's history, so the forge's answer is the check. The deletion is leased on `expected`, so a branch pushed to since the merge is kept. |
| `git-push-pr-head` | `worktree branch number head_repo head_branch expected` | The maintainer-fixup push: fast-forwards `head_branch` of `head_repo`, the head of upstream pull request `number`, from `expected` (its full SHA) to local `branch`'s commit. The caller names the destination so the confirmation shows it, and the forge (`gh api repos/<upstream>/pulls/<number>`) must report that same head. Refused unless the pull request is open against the upstream repository, its head is still `expected`, `branch` adds at most 10 commits on top of `expected` and none of them is a merge, except one of the upstream `pr_base` (fetched by the operation; see `git-merge-upstream`), whose upstream commits do not count towards the 10 (so no other local history goes along, and nothing of the contributor's is rewritten), and the head branch is not protected; a head in a contributor's fork also needs the author to allow edits from maintainers, and one on the upstream repository an `upstream_push` glob. Leased on `expected`, `--no-verify`; run the pre-push checks in the sandbox first. |
| `git-fast-forward-pr` | `checkout number expected` | Lands upstream pull request `number` by fast-forwarding its base branch to its head, `expected` (its full SHA), so each commit keeps its identity: the way a release test branch built with `git-backport-pick` lands. The forge (`gh api repos/<upstream>/pulls/<number>`) must report the pull request open against the upstream repository with its head at `expected`, and its base must match a `fast_forward_bases` glob (none by default, so a policy opts in; such a base is protected otherwise). The base's tip, asked of the policy's upstream URL now (never a local ref), must be an ancestor of `expected`, reached through parent links re-hashed against their names as `git-rebase` checks `onto`. A committer's push skips review too, so what lands must show that it came through vetted operations: the commits between the base's tip and `expected`, read through re-hashed parent links, must be a linear series, and each must be signed by a key you trust (your keyring or allowed-signers file; `%G?` is `G`, checked as `git-cherry-pick` checks a replay), as `git-backport-pick` and `git-commit` sign them, so a commit the agent made in the sandbox, or one someone else pushed to the pull request with a key you do not trust, refuses, naming it; a user whose git configuration does not sign commits is refused, since nothing then proves where the commits came from. The required checks run the head's own workflow definitions and local actions, and a harness file on the branch's tip is later written outside the sandbox (see `git-worktree-add`), so a commit in that range that changes a path under `.github/workflows/` or `.github/actions/`, `.asf.yaml`, or a harness path (the `HARNESS_PATHS` and the policy's `harness_paths`) refuses: such a change lands on the line through its own reviewed pull request first, unless the commit is a `-x` pick of a plain commit reached from the upstream `pr_base` (verified as `git-backport-pick` verifies it) whose change to those paths, each path's entry before and after, is the very same. A committer's push is not held by the branch's required checks, so this operation holds it: every check the base requires must report success on `expected`: the union of the `required_status_checks` of its active rules (`gh api repos/<upstream>/rules/branches/<base>`) and of its classic branch protection (`gh api repos/<upstream>/branches/<base>`, which must say whether the branch is protected, and a protected branch must answer with a readable list of required checks, or the operation refuses). Each is matched by name to the check runs (`commits/<expected>/check-runs`, every run, the newest of each app counting) and statuses (`commits/<expected>/status`). A check pinned to an app (`integration_id`, or `app_id` in classic protection) counts only from that app's check runs, never from another app or a status of the same name. An unpinned one needs a successful check run of that name and must pass in every source that reports it (each app's check runs, and the statuses): a status can refuse it but never satisfy it alone, since anyone who can write to the repository can post one, and a green result in one source never hides a red one in another. A check missing, pending or with any other conclusion refuses, naming it, and so does a base with no required check at all. One required name is left out, `fast-forward-only` (not pinned to an app): a status under it stays pending to hold the merge button on a pull request that must land this way, so the operation does not wait for it, and it does not count as a required check either. A neutral or skipped check, which GitHub counts as passing, refuses too, and the refusal says to re-run it or fix the gate job so that it reports success. Pushes `<expected>:refs/heads/<base>` to the upstream URL, never forced, `--no-verify`; run the pre-push checks in the sandbox first. GitHub then marks the pull request merged. |
| `git-worktree-sync` | `worktree commit` | Moves a clean linked worktree's branch to `commit` with `git reset --keep`, and prints the commit it was on. The main checkout moves only on `pr_base`, only as a fast-forward, and only to a commit in upstream's history as the policy's upstream URL reports it during the call: that brings it up to date without leaving the sandbox. When the move changes the vetted-ops policy, the result says so, and the operations refuse until `vetted-op-approve` approves it again. |
| `git-rebase` | `worktree onto expected` | Rebases the clean topic branch checked out in `worktree` (never a protected one) onto `onto`, a full SHA on the upstream `pr_base`: the operation fetches `pr_base` itself, from the policy's URL, and checks `onto` against the commit that fetch returned, never against a remote-tracking ref a sandboxed fetch could also write, and reaches it from that commit through parent links re-hashed against their names, as `git-switch` does, `onto`'s own commit object included, so a forged object or history in the agent-writable `.git` does not count. `expected` is the branch's current full SHA, so a branch that moved after the user approved the call is refused, and so is one that moves during the checks, with nothing changed. The branch is moved only if it is still at `expected` at that instant. A branch also checked out in another worktree is refused, and so is a branch with merge commits over `onto`, since a rebase would flatten them. `git rebase` itself does not run, and nothing in the git directory is read as the state of a rebase: each commit is merged onto the previous one (`git merge-tree`) and committed (`git commit-tree`) in the object store, and the branch, the index and the files change once, after the last one and after the harness files of the result were checked. Each commit keeps its author, date, encoding and message; one that git would not keep as it is (a message that is not UTF-8 and names no other encoding, an author name in quotes) is refused. A commit whose change upstream already has is dropped, and one that was empty from the start is kept. Signing follows the user's global git configuration, and when that signs commits, every commit replayed must already carry the user's good signature (`%G?` is `G`, verified here, outside the sandbox): one made through `git-commit` or signed by the user, never one the agent committed unsigned in the sandbox. A user who does not sign gets no signature from the rebase and no such check. No recorded resolution (`rerere`), stash, editor or hook takes part. On a conflict nothing was written yet, so the branch, the index and the files stay as they were, and the conflicting paths are named: start a fresh branch on `onto`, replay the commits one by one with `git-cherry-pick`, and make the one that conflicts again in the sandbox and commit it with `git-commit`. |
| `git-cherry-pick` | `worktree commit expected` | Replays one plain (non-merge) `commit` onto the clean topic branch checked out in `worktree` (never a protected one), at `expected`: the way to finish a rebase that conflicted, one commit at a time. Signing follows the user's global git configuration, and when that signs commits, `commit` must already carry the user's good signature, so an unsigned commit the agent made in the sandbox is never signed. No recorded resolution, editor or hook takes part. On a conflict it goes back to `expected`, never to a commit named in the git directory, checks the harness files that wrote as after any other command, and names the conflicting paths (a branch that moved meanwhile is left for the user to check); a pick that landed on a branch or tip that moved after the checks is refused and left for the user to check. A commit whose change the branch already has leaves the branch where it is, and the result says so. |
| `git-backport-pick` | `worktree commit expected` | Replays one plain (non-merge) `commit` of the upstream `pr_base` onto the clean topic branch checked out in `worktree` (never a protected one), at `expected`, with `git cherry-pick -x`: the way to build a release-line branch from the squash-merge commits upstream already has, each recording `(cherry picked from commit …)` and keeping its original author. Those commits are signed by the forge, never by the user, so where `git-cherry-pick` asks for the user's signature this asks where the commit is: the operation fetches `pr_base` from the policy's URL and reaches `commit` from the commit that fetch returned through parent links re-hashed against their names, as `git-rebase` checks `onto`, so the commit and its history are upstream's, and a commit only in the local object store, or behind a ref or forged object in the agent-writable `.git`, is refused. The new commit is signed per the user's global git configuration. Unlike `git-cherry-pick`, a commit that changes a harness file is replayed, since upstream reviewed it and the sandbox cannot write those files: after the pick, every harness path the commit changed must have exactly the entry (blob and mode) it has in `commit` itself, and the result names each harness path written; a path that ends up otherwise, such as a clean merge with the branch's own content, refuses and the branch goes back to `expected`. The branch's own harness files may differ from upstream's where it left `pr_base` when they are those at the upstream tip of a `fast_forward_bases` branch, as for `git-worktree-add`. Other harness-file checks, conflict handling (back to `expected`, conflicting paths named), a branch that moved, and a change the branch already has are as for `git-cherry-pick`; a conflict is made again in the sandbox and committed with `git-commit`, with the `(cherry picked from commit …)` line, which the error names, as the last line of its message: a later sync finds the change on the branch by it. |
| `git-merge-upstream` | `worktree onto expected pr` | Merges `onto`, a full SHA on the upstream `pr_base` (fetched by the operation, as for `git-rebase`), into the clean topic branch checked out in `worktree` (never a protected one), at `expected`: for a branch whose history must stay as it is, such as a contributor's pull request. The merge commit has a fixed message (`Merge <upstream> <pr_base> into <branch>`) and is signed per the user's configuration. When that signs commits, the commits the merge vouches for must already carry the user's good signature: with `pr` set to `none` (the user's own branch), every commit not on upstream; with `pr` a pull request number, only the commits on top of that pull request's head, which the forge must report as open against the upstream repository and the branch must build on. The contributor's own commits are theirs, already published, and never carry the user's signature. No recorded resolution, stash, editor, merge log or hook takes part. On a conflict it aborts and names the conflicting paths; a merge that landed on a branch or tip that moved after the checks is refused and left for the user to check. The merge is computed in the object store (`git merge-tree`), committed (`git commit-tree`) and then checked out (`git reset --keep`), so a conflict never touches the working tree and no merge state is left in the git directory. A contributor's branch then goes back with `git-push-pr-head`. |
| `git-switch` | `worktree branch` | Switches a clean working tree (the main checkout or a linked worktree) to an existing local `branch`, with no hook. In the sandbox a switch fails half-way: the harness keeps `.claude/` settings, hooks and skills, the other harnesses' workspace configuration (their hooks, plugins, settings and skills, such as `.github/hooks/`, `.kiro/` and `opencode.json`; the full list is `HARNESS_PATHS` in [`git_ops.py`](src/vetted_ops/git_ops.py)), `.mcp.json`, plugin manifests and the vetted-ops policy read-only (plus the policy's `harness_paths`), so git updates everything else and leaves those as local changes. Editor task, run and MCP configurations (`.vscode/tasks.json`, `.vscode/mcp.json`, `.vscode/settings.json`, `.idea/runConfigurations`, `.cursor/`) count as such files too, since what they name runs outside the sandbox. Out here it can write them, so `branch` must not have changed any of them in its own commits: its version of every such file must be upstream's from where it left `pr_base`. Any branch that left them alone switches, however old. The upstream commit is asked of the policy's upstream URL during the call, never read from a local ref, the fork point must be reached from it through re-hashed parent links, and both trees are walked through objects re-hashed against their names (non-canonical tree modes refused), so neither a moved ref nor a forged object or history in the agent-writable `.git` counts. A branch checked out in another worktree is refused. Paths match at any depth, as a case-insensitive file system sees them (`.Claude/` is `.claude/`), and an entry that replaces a parent directory (a `.github` symlink) counts too. It checks out the commit it checked, detached, requires the index's harness entries to be the verified ones, hashes every harness file it wrote and puts back the verified content of any that differs, and attaches `branch` only if the branch still points there. |
| `git-switch-create` | `worktree branch` | Creates a new topic `branch` (never a protected or an existing one) at upstream's `pr_base` as the policy's upstream URL reports it during the call, never a local ref, and switches the clean working tree to it with every check of `git-switch`; its harness files are upstream's, so nothing of the branch's own is there to refuse. A branch it could not switch to is deleted again. The way to start a change, or a fresh branch to finish a conflicting rebase on, in the main checkout. |
| `git-worktree-add` | `checkout path branch start` | Creates a linked worktree at `path`, directly inside a `worktree_roots` directory, on a new `branch` at `start`. A `start` whose harness files differ from upstream's where it left `pr_base` is refused, unless they are exactly those at the upstream tip of a branch matching a `fast_forward_bases` glob and `start` is that tip or reaches it: the tip is asked of the policy's upstream URL during the call (never a local ref), reached through parent links re-hashed against their names, and its harness entries read through re-hashed trees. That is how a release-line sync starts at the line's tip, whose own reviewed history changed its harness files: a harness file reaches such a tip through a reviewed pull request, or through `git-fast-forward-pr`, which lands one only as a verified pick of the same upstream change. |
| `git-worktree-remove` | `worktree` | Removes a linked worktree that has no changes (never `--force`). |
| `git-worktree-remove-batch` | `list_file` | Removes the linked worktrees listed, one path per line, in a workspace file (at most 50), each as `git-worktree-remove` does. The whole list is checked first: an empty or oversized list, a duplicate, or an entry that is not a linked worktree of a policy checkout removes nothing. A worktree with changes is then kept while the rest still go, and the operation fails at the end with one line per worktree and `removed N of M`. A separate name, so a policy grants it on its own. |
| `git-stage` | `worktree paths_file` | Stages exactly the relative paths listed, one per line, in `paths_file` (a workspace file): a listed path is a name, so no glob or `:(magic)` widens the set, and nothing outside the worktree or under `.git` is accepted. Each path is a file, a symlink or a tracked path that is gone (staged as a deletion); a directory, a submodule included, is refused, so its files are listed one by one. Each file is opened one directory at a time from the worktree's own descriptor, never through a symlink, stored with `git hash-object` and entered in the index by its object name, so git opens no listed path by name; the mode, the user's line-ending settings and a conflict's resolution come out as with `git add`. A tracked file is staged even when an ignore rule covers its directory (such as a global excludes file listing `.codex`); a new file that an ignore rule covers is refused. So is a file named `.env`, `.env.local` or `.env.*.local`: the sandbox does not let commands read those, and a staged file's content is readable in the object store. The whole list is checked before the index changes. At most 500 paths per call. |
| `git-commit` | `worktree message_file` | Commits what is staged on the current branch (never a protected one, never `--amend`), message from `message_file` (a workspace file), with `--no-verify`. Signing follows the user's global git configuration. Refused unless `vetted-op-checks` passed every staged path, with the content it is staged with, in the sandbox: no hook runs out here, and nothing goes in unchecked. |
| `git-fetch` | `checkout branch` | Fetches upstream `branch` into `refs/remotes/<upstream_remote>/<branch>` from the URL built from the policy, never from a remote the repository configures; no tags, no submodules. |
| `git-pr-create` | `checkout branch title body_file` | Opens a pull request from `<fork owner>:<branch>` against `pr_base` of the upstream repository (`gh api … /pulls`). The `title` is a command-line parameter, so the confirmation the user approves shows the exact title that will be published; the body comes from a workspace file. Refuses a protected head branch, and any title or body holding a term the publication guard never lets out before disclosure (the list is generated from `magpie_vcs.publication.DEFAULT_TERMS`), except those the policy's `[git] published_terms` names: only a published record's identifier (`CVE id`, `CVE`), in a site repository's policy, and only when the forge's compare of the pushed branch against `pr_base` (`gh api …/compare/<pr_base>...<fork owner>:<branch>`, its head the local branch's commit) lists every changed file under `[git] published_paths`; otherwise the normal scan applies. When the policy's upstream is the framework repository itself (`apache/magpie`), the framework's own skill, tool and file names (`FRAMEWORK_IDENTIFIERS`, such as `generate-cve-json`) are cut out before the scan and the bare word `CVE` / `CVEs` (`FRAMEWORK_ALLOWED_TERMS`) is let through; a CVE id, security-fix framing and every other term are still refused. |

Every operation that writes a tree applies `git-switch`'s harness-file check through the same code,
since what it writes lands outside the sandbox.
`git-worktree-sync` and `git-worktree-add` take a commit whose harness files are the ones already checked out
(in the worktree, or in the main checkout for a new worktree) or upstream's where the commit left `pr_base`,
asked of the policy's URL as for `git-switch`; a commit that changed them in its own history is refused.
`git-worktree-add` and `git-backport-pick` also take harness files equal to those at the upstream tip of a `fast_forward_bases` branch that the commit is or reaches, verified the same way; no other operation does.
Already checked out means that `HEAD` has the same entries and the files on disk hold that content:
the files are read and compared, since neither a ref nor the index says what is on disk.
`git-cherry-pick`, `git-backport-pick` and `git-merge-upstream` ask the same of the branch they act on,
so a harness file the branch changed in its own commits and that is not on disk as the branch has it refuses the operation.
`git-cherry-pick` refuses a commit that changes a harness file, and `git-rebase` a branch any of whose replayed commits does,
even one a later commit takes back.
`git-backport-pick` replays such a commit, which upstream reviewed, only when every harness path it changed ends up exactly as the commit has it, and names those paths; otherwise it goes back to `expected`.
`git-merge-upstream` refuses only a harness file both the branch and upstream changed:
the merge would write it with content neither side has; a file only one side changed ends up as that side has it.
In every operation that needs a clean working tree, a harness file marked assume-unchanged or skip-worktree in the index
that is on disk with other content counts as a local change, although `git status` does not report it.
After the command, the index's harness entries must be the verified ones, and the files written are hashed again
and put back where they differ (for a new worktree, which is reached only through its descriptor, the index is checked).

From a change to an open pull request, then, with each step confirmed:
`git-worktree-add` (or `git-fetch` + `git-worktree-sync` to refresh one, or
`git-fetch` + `git-rebase` to bring a topic branch up to date), edit in
the sandbox, `vetted-op-checks <worktree> <workspace>/<paths-file>` in the sandbox,
`git-stage` with the same paths file, `git-commit`,
`git-push-branch … fork <branch> new`, `git-pr-create`.

In a linked worktree whose git directory the sandbox cannot read (a worktree
under `~/.cache/` of a checkout the sandbox denies), `vetted-op-checks` computes
the blob ids itself, as `git hash-object --no-filters` would in a SHA-1
repository (a SHA-256 one never matches, so `git-commit` refuses), and refuses
when the worktree has a hook configuration: the hook manager runs git, which
cannot open that git directory. A records site may opt out of its own hooks on
this route: `[git] site_hooks = "skip"`, valid only in a policy that sets
`published_paths` (never from `operator-git.toml`). Then `vetted-op-checks
--skip-site-hooks` records the checks as `skipped: site hooks off by policy`,
with the computed blob ids, and `git-commit` accepts that record only under
such a policy; under any other it refuses. The site's CI still runs the hooks on
the pull request, which changes only the records files.

The read and write dispatchers take `--policy-from <absolute dir>` too, so
`vetted-op-read --policy-from <site checkout> --save <name> repo-file <path> <base>`
reads a site repository's file from the forge through its own policy.
On every dispatcher the directory must be a `checkouts` entry of your own
`operator-git.toml` (checked before anything on disk is looked at), the policy
found there must be an approved copy, and its upstream's table must list that
checkout: `vetted-op-read` runs without a prompt, so it must not be pointed at
an arbitrary directory, to probe the host or to read through another project's
policy. `approval-status`, `source` and `host-probes` refuse the option.

`vetted-op-checks` is the one vetted-ops command that runs *inside* the
sandbox (no `excludedCommands` entry names it, and a test keeps it that way):
it runs the worktree's hook configuration on the listed paths (for prek,
`prek run --files <paths>`) and, when they pass, records each path's content
beside the paths file, in `<workspace>/checks/`. `git-commit` reads that
record from its own policy's workspace and refuses a staged path that is
missing from it or staged with other content. The record is in a
sandbox-writable directory, so it keeps an agent honest the way CI does; it
is not a proof against one set on forging it.

It starts from `~/.cache/apache-magpie/vetted-ops/current`, a copy of this package the
plugin's session hook keeps for each installed version (`hooks/link-stable-path.sh`):
the sandbox cannot read `~/.claude/magpie/` or the plugin cache behind it. The copy is
sandbox-writable, which grants nothing to a command that runs sandboxed; every command
that runs outside the sandbox keeps starting from `~/.claude/magpie/`, which the agent
cannot edit. In a framework checkout, `uv run --project tools/vetted-ops vetted-op-checks …`
does the same.
Start it with `uv run --project`, never `uvx --from`: `uvx` writes uv's tool directory
(`~/.local/share/uv/tools`), which [host-only uv state](https://github.com/apache/magpie/blob/main/docs/setup/secure-agent-setup.md#host-only-uv-state)
keeps read-only to the sandbox, so it fails before the checks run.

```bash
uv run --project ~/.cache/apache-magpie/vetted-ops/current vetted-op-checks ~/code/project/.worktrees/fix-thing \
  ~/.cache/apache-magpie/vetted-ops-workspace/fix-thing-paths
```

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git --caller <skill> git-push-branch \
  ~/code/project fix-thing fork fix-thing 0123…(40 hex)
```

They are bounded by `[git]` values from two places.
The shared policy's `[git]` table holds what the project decides, the same for everyone who approves it:

```toml
[git]
# Branches a push may create or move on [repos] upstream. Empty or absent: never.
upstream_push = ["ci-*", "stack/*"]
# Upstream branches git-fast-forward-pr may fast-forward to a pull request's commits (a release test branch).
# A policy opts in; empty or absent: none.
fast_forward_bases = ["v*-test"]
# Added to the built-in list (main, master, trunk, develop, gh-pages, release*, v*-test, v*-stable, *-stable, asf-site).
protected = ["prod"]
# The upstream branch git-pr-create targets. Default: main.
pr_base = "main"
# The forge pushes and pull requests go to. Default: github.com.
host = "github.com"
# Files that steer the agent outside the sandbox, added to git-switch's built-in
# list (HARNESS_PATHS in git_ops.py: the known workspace configuration of agent harnesses,
# such as .claude, .codex, .github/hooks and .kiro, .mcp.json, editor settings, tasks and
# run configurations, plugin manifests, the vetted-ops policy layers): git-switch writes
# only upstream's version of them. Not in it: .env (add it here when Aider reads a tracked
# one), and shell tools' files (.envrc, mise.toml, .tool-versions).
harness_paths = ["tools/agent-settings.template.json"]
# Never-publish terms git-pr-create lets through: only "CVE id" and "CVE", and only in the
# policy of a site repository whose pull requests add records already public. Default: none.
# published_terms = ["CVE id", "CVE"]
# Required with published_terms: relative path prefixes (no globs, no ..) the exemption is
# bound to. It applies only to a branch whose every changed file, as the forge lists it, is under one.
# published_paths = ["content/security/json"]
```

The policy is discovered from the working directory, or from the absolute
directory `--policy-from <dir>` names (`vetted-op-git --caller <skill>
--policy-from <dir> <operation> …`), which must be a checkout your
`operator-git.toml` lists for the repository the policy there names. Either way
only an approved policy acts, so the option widens nothing; it lets a session in the tracker repository reach the
site repository's own policy without leaving its working directory (a `cd` into
the site checkout would put the command back in the sandbox), and the confirmation
shows which policy the call uses.

Where your clones, worktrees and fork are differs per person, so it does not belong in a policy everyone commits and approves.
Each operator keeps those values in `~/.config/apache-magpie/vetted-ops/operator-git.toml`, one table per upstream repository, picked by the policy's `[repos] upstream`:

```toml
["acme/project"]
# Main checkouts the operations may act on; their linked worktrees count too.
checkouts = ["~/code/project"]
# Pushed over git@<host>:<repo>.git (transport = "https" for https://<host>/<repo>.git).
fork = "alice/project"
transport = "ssh"
# Directories new worktrees may be created in, directly. Each must exist, be
# owned by you and be writable by nobody else (mkdir -m 700).
worktree_roots = ["~/.cache/apache-magpie/worktrees"]
# Remote-tracking namespace git-fetch writes to (refs/remotes/<this>/<branch>). Default: upstream.
upstream_remote = "upstream"
# Added to the policy's list; an operator can protect more branches, never fewer.
protected = ["my-wip-*"]
```

That directory is outside every repository and every sandbox-writable root, and `Edit`-denied, so the file needs no separate approval step: only you put it there.
Its tables may set only `checkouts`, `fork`, `worktree_roots`, `upstream_remote`, `transport` and `protected`; a project key there (`upstream_push`, `fast_forward_bases`, `pr_base`, `host`, `harness_paths`, `published_terms`, `published_paths`) is refused, so nothing in it widens what the shared policy allows.
Its values win over the same keys in the policy, which keeps an older policy that still carries them working.
The file is never one of the approved policies, even byte-for-byte.
With neither source naming a value for the upstream, every git operation refuses, and skills fall back to handing over the commands.
`vetted-op-git policy` prints the effective values, each with the file it came from.

`git-stage`, `git-commit` and `git-pr-create` read their path list, message
and body from the policy's top-level `workspace`, under the same checks
as every body file (`vetted-op` above), so the confirmation shows a file the
agent wrote there and the operation reads exactly that file.

What makes running git unsandboxed acceptable here:

- **Closed destinations.** A push goes to a URL built from the policy's
  repository names, never to a remote the repository configures. Protected
  branches are refused whatever the policy says, and upstream takes only
  branches matching `upstream_push`.
- **Nothing lost silently.** Every push carries a lease on the full SHA the
  caller expects (`new` for a branch that must not exist yet), so a branch
  someone else moved is never overwritten, and moving a branch to a commit with
  nothing over a remote's default branch (an emptied rebase, which would close
  the pull request it heads) is refused, as agent-guard's `empty-rebase` guard
  refuses the plain `git push`. A worktree moves only when it has
  no local changes, and the previous commit is printed and stays in the reflog.
- **No repository configuration steers git.** Keys such as `core.sshCommand`,
  `url.*.insteadOf`, `filter.*`, `core.fsmonitor`, `core.hooksPath` or
  `include.path` can be planted in a repository's own config; the operation
  refuses to run while the local or worktree config holds any key outside a
  short list of inert ones (remotes, branch tracking, `user.name`, …,
  and `lfs.repositoryformatversion` with, for an `http(s)` endpoint,
  `lfs.<url>/info/lfs.access` and `lfs.<url>/info/lfs.locksverify`: Git LFS
  writes them into any repository its commands or hooks run in, and only Git
  LFS, which nothing here runs, reads them). Global
  and system configuration are the user's own and stay in effect, so an SSH
  wrapper or touch overlay configured there keeps working. The check covers
  every working tree the operation runs git in, and runs again right before
  the command that acts.
- **No borrowed history or objects, no links in the git directory.** A
  repository with `.git/info/grafts` (it rewrites the history git reports)
  or `.git/objects/info/alternates` (git would read objects from another
  store, and a push could send them; an empty regular file, which the Linux
  sandbox leaves behind, names no store and is accepted) is refused, and so is a shallow clone
  (`.git/shallow`: the checks could miss commits before its boundary; run
  `git fetch --unshallow` first), and one with a
  link git could write through: a symbolic or hard link at the top of its git
  directory (`COMMIT_EDITMSG`, `index`, `HEAD`, …), a symbolic link anywhere
  under `objects`, `refs`, `logs`, `reftable`, `rr-cache` or the state
  directories of a rebase or cherry-pick, or a hard-linked reflog. A linked
  `hooks` directory is fine, since no repository hook runs.
  The check is the last step of the configuration check, and a rebase, a
  cherry-pick and a merge repeat it after verifying signatures; a link
  created between it and the git command is not caught, as for grafts.
- **A replayed change stays on its path.** `git-rebase`,
  `git-cherry-pick` and `git-backport-pick` run with rename detection off, so a
  change to a file the other side renamed is a conflict, not a change to the renamed file.
- **No state left in the git directory is acted on.** `rerere` is off on every
  call, whatever the configuration says, so `git-commit` neither records nor
  replays a conflict resolution. Changes git set aside for an unfinished merge
  (`MERGE_AUTOSTASH`) are uncommitted changes: `git-commit` and every operation
  that needs a clean working tree refuse until you finish or abort that merge.
  Git applies such changes by running `git stash`, and every call pins a value
  that stops that command, so none that appear during an operation are written.
- **Pinned on every call**, so a key added between that check and the command
  cannot take effect: no file-system monitor, no automatic gc or maintenance,
  only `https` and `ssh` transports, `core.sshCommand` set to the user's global
  value (or `ssh`), and hooks off wherever they are not wanted. Attributes are
  read from the empty tree, so no `.gitattributes` can switch on a filter
  (the cost: a worktree is checked out without line-ending conversion).
  Every filter driver the configuration defines, the user's global and system
  ones included, also gets an empty `clean`, `smudge` and `process` command and
  `required=false`; the list is read again for every git call, so no filter
  runs from the user's own attributes file, or from a driver and a
  `.git/info/attributes` that appear after the check. A repository that uses
  Git LFS is refused: a non-empty `lfs/objects` store in its git directory
  (an empty `lfs/objects`, and the `lfs/tmp` and `lfs/cache`, which Git LFS
  leaves in any repository its commands or hooks run in, do not count), or `filter=lfs`
  in a `.gitattributes` in the index, `HEAD` or a commit the operation checks out,
  since a file would be staged whole and a push would not upload its objects.
  Submodules are not entered (`submodule.recurse=false`, the clean-tree
  check passes `--ignore-submodules=dirty`, conflicting paths are read from the
  index, and a switch is `--quiet`, since git would look inside each submodule
  to list the local changes it kept), and a partial clone fetches no
  missing object (`GIT_NO_LAZY_FETCH=1`). A push sends the one ref, never
  tags (`--no-follow-tags`), and
  `GIT_ALLOW_PROTOCOL` limits transports whatever the configuration says.
- **Directories are held, not named.** Each validated directory is opened
  without following a symlink at any component, and git runs inside it by
  descriptor, so a directory swapped for a symlink after the checks cannot
  send git elsewhere. A new worktree is created through its root's descriptor
  and added as `.`, so git names its administrative directory `-` (`-1`, …).
  This holds for the top of a worktree, not for the directories inside it.
  Git writes the files of a checkout by name, so if another process replaces
  a directory in the worktree while an operation checks files out, those files
  can be written outside the worktree.
  Let no other command change a worktree while an operation runs in it.
  A URL rewrite (`url.*.insteadOf`) cannot be pinned away: that it cannot
  appear while the confirmed command runs rests on the harness keeping
  `.git/config` write-protected, as Claude Code's sandbox does.
- **No environment steers git.** Every `GIT_*` variable is dropped, `HOME`
  comes from the password database and `XDG_CONFIG_HOME` is dropped, so the
  global configuration git reads is the account's own.
- **Hooks never run.** No operation runs a hook: every operation sets
  `core.hooksPath=/dev/null`, and a push or commit also passes `--no-verify`. A
  `pre-push` hook is code the agent can write (`.git/hooks/pre-push`, or a
  hook manager reading its configuration from the working tree), and the
  confirmation shows the push, not what the hook would execute, so running it
  here would run agent-written code outside the sandbox. The push-time checks
  still run: the caller runs them inside the sandbox first (for prek,
  `prek run --hook-stage pre-push --from-ref <base> --to-ref <branch>`), fixes
  what they report, and only then pushes. Before `git-commit` the checks are
  enforced: `vetted-op-checks` runs them in the sandbox and records the
  content they passed, and `git-commit` refuses anything else.
- **Public text is scanned.** `git-pr-create` refuses a title or body holding
  a never-publish term before it calls `gh`, with the same list the guard
  applies (generated by `tools/dev/sync-forbidden-terms.py`, checked for drift
  in pre-commit), because the guard does not read the files this operation
  publishes.
- **Unapproved policy, dry run.** `--dry-run` against a policy that is not an
  approved copy checks the parameters and runs no git command; only an
  approved policy prints the command it would run.

Everything else git does in a sandboxed session stays there. A plain rebase
onto an upstream `pr_base` commit is `git-rebase`. Any other history rewrite for
a branch checked out in a worktree you did not create (a squash, a reorder, a
conflict resolution, a branch with merge commits) is done in a scratch clone (`git clone --shared <checkout> <scratch>`), fetched back into the main
checkout, pushed with `git-push-branch` and applied with `git-worktree-sync`.

## Cloud reads through `vetted-op-cloud`

`vetted-op-cloud` runs describe, list and get calls to the `aws`, `gcloud` and `az` CLIs, for the cloud checks of the repo-health family.
It is built like the other dispatchers: a closed catalogue of argv templates, executed with `subprocess.run(..., shell=False)`, and parameters that cannot become a flag, a path or a second argument.

```bash
vetted-op-cloud list-ops                     # the catalogue
vetted-op-cloud policy                       # the [cloud] scopes, as JSON
vetted-op-cloud --caller <name> [--scope <id>] <operation> [name=value …]
vetted-op-cloud --caller <name> <operation> [name=value …] --dry-run   # print argv, run nothing
vetted-op-cloud --caller <name> [--scope <id>] batch <plan.json> --save <name>   # a plan of reads, saved to one file
```

Exit codes are those of `vetted-op`: `0` ok, `2` usage, `3` refused by policy or validation, `4` the provider CLI failed or printed something other than JSON.

- **Reads only.**
  The catalogue holds describe, list and get calls, so there is no write to refuse, and an operation it does not name is refused.
  A test scans every template's command words and fails on a verb such as `create`, `update`, `put`, `delete`, `set`, `attach`, `add`, `remove`, `enable`, `disable` or `rotate`.
- **Named, validated parameters.**
  Each parameter is passed as `name=value`, only the names the operation declares, each once.
  A value is refused when it starts with `-`, contains `..`, or holds whitespace, a control character or a shell metacharacter, and it must match its parameter's pattern in full (a role name, an ARN of the policy's own account or of AWS, a bucket name, a GUID).
  Each template token is filled in on its own, so a value is always exactly one argument.
- **Scope from policy.**
  The AWS profile and region, the Google Cloud project and impersonated service account, and the Azure subscription come from the policy's `[cloud]` table, never from a parameter.
  When the policy lists several accounts, projects or subscriptions, `--scope` picks one of those, and nothing else.
  An AWS ARN must name the selected account (or `aws`, for AWS managed policies), and a Google Cloud service account must belong to the selected project (`@<project>.iam.gserviceaccount.com`).
  Before any `az` call, `az account show` must name the policy's tenant for the active account, and `az account show --subscription <id>` the selected subscription in that tenant; `az ad` commands take neither a tenant nor a subscription, so this check is what pins them.
  A bucket or storage account must be listed in the provider's `buckets` or `storage_accounts`; a provider without that list refuses every storage read.
  A Key Vault whose diagnostic settings are read must be listed by full resource ID in `key_vaults`; without that list every Key Vault read is refused.
- **Credential material never printed.**
  Every call asks for JSON output, and output that does not parse as JSON is not shown.
  Fields that hold secret values, key material, tokens or passwords (`SecretAccessKey`, `SessionToken`, `privateKeyData`, `secretText`, `hint`, `password`, names ending in `Token` or `Secret`, and `key` or `value` inside a list of credentials) are removed at any depth.
  The operations that list credentials (`aws-iam-list-access-keys`, `aws-iam-get-access-key-last-used`, `gcp-service-account-keys-list`, `az-ad-app-credential-list`, `az-ad-app-certificate-list`) keep only the kind, identifier and dates.
  When a CLI fails, its error output is shown redacted and capped: URLs keep only scheme and host, and anything shaped like a token, a key, a key ID or a device code is replaced, so sign-in links and one-time codes never reach the caller.
- **A dedicated configuration, a minimal environment.**
  The child process gets `HOME`, the safe entries of `PATH` (see below), the locale, and its provider's configuration location under `~/.config/apache-magpie/cloud/`: `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` in `aws/`, `CLOUDSDK_CONFIG` as `gcloud/`, `AZURE_CONFIG_DIR` as `azure/`.
  No provider credential variable, profile selection or other configuration path reaches it, and the AWS CLI's instance metadata lookup is turned off.
  It starts in `/`, never in the caller's folder, so what a call does does not depend on where it is made; `az` also gets `PYTHONSAFEPATH=1`.
  A CLI that is a version manager's shim (pyenv, asdf) therefore needs its version pinned at home level, since the project's pin file is no longer seen.
  A mise shim is a link to `mise` itself and does not work here, because the CLI runs by its real path: put the CLI's own folder on `PATH`.
- **The CLI from a safe location only.**
  The child's `PATH` keeps only directories that, by their real path, are owned by root or you, are writable by no one else (nor is any directory above them), and lie outside the workspace, the checkout, the temporary directories, `~/.cache` and `~/.claude`; every other entry is dropped, so neither the CLI nor a program it starts through `PATH` (gcloud's and az's Python) comes from a location an agent may write.
  The CLI is looked up on that `PATH`, its file is checked the same way (a regular executable file, by its real path), and it runs by that absolute path.
  `[cloud.<provider>] cli` names the CLI's absolute path instead, and must pass the same checks; without a safe CLI the call is refused.
- **Proxy and CA bundle from the policy only.**
  No proxy, CA-bundle or TLS-verification variable is taken from the caller's environment (`HTTPS_PROXY`, `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `AWS_CA_BUNDLE`, `CLOUDSDK_CORE_CUSTOM_CA_CERTS_FILE`, `CLOUDSDK_PROXY_*`, `AZURE_CLI_DISABLE_CONNECTION_VERIFICATION` and the rest of `NETWORK_VARIABLES` in [`cloud.py`](src/vetted_ops/cloud.py)).
  The dispatcher sets them only from `[cloud] https_proxy` (scheme, host and port, nothing else) and `[cloud] ca_bundle`.
  The CA bundle must be an absolute path with no symlink on it, to a regular file owned by you or root that no other account may write, under a system location (`/etc`, `/usr`, `/opt`, `/Library`, `/System`) or `~/.config/apache-magpie/cloud/`, and outside the workspace, the checkout, the temporary directories, `~/.cache` and `~/.claude`.
- **The policy of the current checkout.**
  The policy is discovered from the working directory and must be the approved copy, as for the other entry points; there is no `--config`.
  A dry run and `policy` accept a policy not yet approved, because they run nothing.
- **Single sign-on only, checked before the call.**
  `SESSION_CHECKS` in [`cloud.py`](src/vetted_ops/cloud.py) maps each provider to a check that runs after the CLI is found and before the operation, and refuses by raising.
  For AWS, the dedicated `credentials` file must be absent or empty, `aws configure list` must show the profile's credentials as `sso`, and `aws sts get-caller-identity` must name the policy's account through an IAM Identity Center (`AWSReservedSSO_…`) role.
  For Google Cloud, `gcloud auth list` must show an active account and no service account (one is listed only after a key-file login), and `gcloud config list` must set neither `auth/credential_file_override` nor `auth/access_token_file`; every call then impersonates the policy's service account.
  For Azure, no service principal entry may sit in the dedicated folder, and `az account show` must name an account of type `user`.
  The checks read the CLI's answers and the folder's file metadata only, never a credential value, and a refusal or a failed call prints the login command for the maintainer's own terminal.
  [Single sign-on access for the cloud CLIs](https://github.com/apache/magpie/blob/main/docs/repo-health/cloud-login.md) is the login guide for each provider.

The `[cloud]` table and the caller grants live in the policy:

```toml
[cloud]
https_proxy = "http://127.0.0.1:3128"    # optional
ca_bundle = "/Users/me/.config/apache-magpie/cloud/ca.pem"   # optional

[cloud.aws]
region = "us-east-1"                     # optional; the default
# cli = "/usr/local/bin/aws"             # optional; instead of the PATH lookup
buckets = ["example-docs-live"]          # the only buckets storage reads accept
[cloud.aws.accounts]
"123456789012" = "magpie-audit"          # account ID = single sign-on profile in ~/.config/apache-magpie/cloud/aws/config

[cloud.gcp]
projects = ["example-project"]
impersonate = "magpie-audit@example-project.iam.gserviceaccount.com"
buckets = ["example-docs-live"]

[cloud.azure]
tenant = "00000000-0000-0000-0000-000000000000"
subscriptions = ["00000000-0000-0000-0000-000000000000"]
storage_accounts = ["exampledocs"]
key_vaults = ["/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ci/providers/Microsoft.KeyVault/vaults/example-vault"]

[callers]
repo-hardening-audit = ["aws-iam-list-roles", "aws-iam-get-role", "gcp-wif-pools-list", "az-role-assignment-list"]
```

A provider the table leaves out cannot be called, a storage target it does not list cannot be read, and a caller runs only the operations granted to it.

| Provider | Operations |
|---|---|
| AWS | `aws-iam-list-oidc-providers`, `aws-iam-get-oidc-provider`, `aws-iam-list-roles`, `aws-iam-get-role`, `aws-iam-list-attached-role-policies`, `aws-iam-list-role-policies`, `aws-iam-get-role-policy`, `aws-iam-get-policy`, `aws-iam-get-policy-version`, `aws-iam-list-access-keys`, `aws-iam-get-access-key-last-used`, `aws-s3api-get-bucket-versioning`, `aws-s3api-get-bucket-lifecycle-configuration`, `aws-s3api-get-object-lock-configuration`, `aws-s3api-get-bucket-policy`, `aws-cloudtrail-describe-trails`, `aws-cloudtrail-get-trail-status`, `aws-cloudtrail-get-event-selectors` (a trail name, or the ARN of a trail in the scope's own account) |
| Google Cloud | `gcp-wif-pools-list`, `gcp-wif-providers-list`, `gcp-wif-provider-describe`, `gcp-service-accounts-list`, `gcp-service-account-get-iam-policy`, `gcp-service-account-keys-list` (user-managed keys only), `gcp-project-get-iam-policy`, `gcp-storage-bucket-describe`, `gcp-storage-bucket-get-iam-policy` (a listed bucket), `gcp-logging-sinks-list`, `gcp-logging-buckets-list`, `gcp-logging-exclusions-list`, `gcp-projects-get-ancestors-iam-policy` (the IAM bindings and audit configs of the project and of its folders and organization), `gcp-org-policy-describe-lifetime-extension` (the effective value of the service account credential lifetime extension constraint) |
| Azure | `az-identity-federated-credential-list`, `az-ad-app-federated-credential-list`, `az-ad-app-credential-list`, `az-ad-app-certificate-list`, `az-ad-app-show`, `az-identity-show`, `az-role-assignment-list`, `az-storage-blob-service-properties-show`, `az-monitor-diagnostic-settings-list` (a Key Vault listed in `key_vaults`, or a listed storage account or its blob service in that subscription), `az-monitor-diagnostic-settings-subscription-list`, `az-storage-account-show` (a listed storage account; returns the whole account object, network rules included, but no access keys), `az-storage-container-immutability-policy-show` |

`vetted-op-cloud list-ops` prints each operation with its parameters.
The secure setup excludes this dispatcher from the sandbox and prompts for each call, including reads.
Its [agent-guard PreToolUse hook](https://github.com/apache/magpie/blob/main/tools/agent-guard/README.md#guards) refuses direct provider commands and requires the installed dispatcher to run alone in the current checkout, without a directory or policy override.
For example, to inspect the catalogue run `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud list-ops`.
Keep the provider folders and the dedicated cloud folder in both the file tool and sandbox deny rules.

### A plan of reads: `batch`

`batch` runs many reads for one confirmation and keeps their outputs out of the caller's context.
A plan names operations and their parameters exactly as single calls take them, all of one provider and one scope:

```json
{"version": 1, "provider": "aws", "scope": "123456789012",
 "reads": [{"op": "aws-iam-list-roles", "params": {}},
           {"op": "aws-iam-get-role", "params": {"role": "ci-release"}}]}
```

- **Nothing a single call could not do.**
  Before anything runs, every entry passes the checks of a single call: the catalogue lookup, the caller's grant, parameter validation, the scope from the policy (`--scope` as for one call), and the argv builder with its account and storage checks.
  An entry of another provider is refused.
  The plan's `scope` must be the account, project or subscription the call selects (the `--scope` given, or the policy's only one); a plan without one, or for another, is refused.
  The first invalid entry refuses the whole plan, naming it (`entry 2: …`), and nothing runs.
  A plan holds at most 500 reads (`MAX_READS` in [`cloud_batch.py`](src/vetted_ops/cloud_batch.py)), and a plan file that is not well formed is refused without quoting it.
- **The save target is checked first.**
  The reads go to `<workspace>/saved/<name>` through the same `save_output` as `vetted-op-read --save`: the `saved/` directory must exist and hold its marker file, and the name is one path component.
  A save that would be refused is refused before the first read.
- **One session check.**
  The CLI is found and the session confirmed once, before the first read (for Azure, the tenant and subscription too).
- **Outputs saved, never printed.**
  Each read's output is filtered as for a single call and written to the saved file only.
  Stdout carries one line per read, `{"op": …, "ok": …, "code": …}`, and a last line, `{"saved": "<path>", "reads": <n>, "failed": <n>}`.
- **A failed read does not stop the batch.**
  It is saved with its exit status, the provider's error code, and its redacted error output.
  The error code is read from the raw error output before redaction cuts it: for AWS the `X` of `An error occurred (X)`, for Google Cloud the status word gcloud prints (`PERMISSION_DENIED`, `NOT_FOUND`) or a `status` or `reason` field, for Azure the `Code` of `ERROR: (Code)`.
  A read that exits 0 with output that is not JSON is saved as a failure with exit `0`, no code, and the dispatcher's own message.
  When any failure shows an expired or missing login (an error code such as `ExpiredToken` or `UNAUTHENTICATED`, or the CLI's own "log in again" text), stderr ends with the same `log in again in your own terminal: <login command>` line a single call prints.

The saved file:

```json
{"version": 1, "provider": "aws", "scope": "123456789012",
 "reads": [{"op": "aws-iam-list-roles", "params": {}, "ok": true, "output": {"Roles": []}},
           {"op": "aws-iam-get-role", "params": {"role": "ci-release"}, "ok": false,
            "exit": 254, "code": "NoSuchEntity", "stderr": "An error occurred (NoSuchEntity) …"}]}
```

Its `scope` is the plan's, which is the scope the reads ran under.
`output` is `null` when the CLI printed nothing.
`batch` exits `0` when the file was written, failed reads included, `3` when the plan, the policy, the session or the save target refuses it, and `2` on a usage error (no plan, no `--save`, or `--dry-run`); `--save` is accepted only with `batch`.

## Wiring it into settings

Replace the wildcard `ask` rules with one `allow` entry, and keep an `ask` on
anything still invoked directly:

```jsonc
"permissions": {
  // The READ dispatcher is allowlisted, and the LABEL dispatcher, which runs
  // only the four label writes and refuses every guarded label (see "The label
  // dispatcher"). Allowlisting `vetted-op` itself would grant every write in
  // the catalogue, since --caller is argv.
  // One launcher form for skills and gatherer agents alike: it points uv at
  // the protected cache, so a sandboxed command cannot change what it runs.
  "allow": [
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label *)"
  ],
  "ask": [
    // The write dispatchers. Excluded from the sandbox below, so never `allow`.
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker *)",
    // The private-tracker batches (see "Batches of private-tracker writes"): never allow.
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch *)",
    // The unprompted twin runs only a `none` policy. An adopter whose policy sets
    // private_tracker_writes = "none" may move this one, and only this one, to allow.
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch-unprompted *)",
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git *)",
    // Cloud reads use separate credentials. Always ask.
    "Bash(~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *)"
  ],
  "deny": [
    // `Edit(path)` is the path rule for every file-writing tool — Write and
    // NotebookEdit included. A `Write(path)` rule is NOT matched by the file
    // permission check, so adding one buys nothing and reads as coverage the
    // deny list does not have.
    "Edit(~/.claude/plugins/cache/apache-magpie/magpie-vetted-ops/**)",
    "Edit(~/.claude/magpie/**)",
    "Edit(.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-overrides/tools/vetted-ops/**)",
    "Edit(~/.config/apache-magpie/vetted-ops/**)",
    "Read(~/.config/apache-magpie/cloud/**)",
    "Edit(~/.config/apache-magpie/cloud/**)",
    "Read(~/.aws/**)",
    "Edit(~/.aws/**)",
    "Read(~/.config/gcloud/**)",
    "Edit(~/.config/gcloud/**)",
    "Read(~/.azure/**)",
    "Edit(~/.azure/**)",
    "Edit(//**/.git/**/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.svn/apache-magpie/tools/vetted-ops/**)",
    "Edit(//**/.apache-magpie-local/tools/vetted-ops/**)"
  ]
}
```

The read dispatcher also needs a `sandbox.excludedCommands` entry, or the
`allow` rule above buys nothing. The framework already excludes bare `gh *`
because a sandboxed `gh` cannot verify TLS — on macOS it fails with
`x509: OSStatus -26276`. A `gh` spawned *inside* `vetted-op-read` is
not a bare `gh` invocation, so it stays sandboxed and every read operation
fails the same way:

```jsonc
"sandbox": {
  "excludedCommands": [
    "gh *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-label *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker-batch-unprompted *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-git *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud *",
    "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op *"
  ]
}
```

The write dispatchers are excluded too: a sandboxed `vetted-op` cannot even read
`~/.claude/magpie/` to start, and its `gh` would fail the same TLS check.
Excluding them is safe for a different reason than the read dispatcher's `allow`.
`vetted-op-read` refuses writes before it consults the policy, so it can run unprompted.
`vetted-op` runs the whole write catalogue, but every operation is a fixed `gh`
argv with no shell, parameters that may not start with `-`, and a body read only
from the owner-only workspace, so unsandboxed it reaches less than the bare `gh *`
already excluded. `vetted-op-tracker` is narrower still: it refuses everything but
the tracker procedures, and their runner refuses any `gh` call outside
`repos/<tracker>/`. The repositories both write to come from the policy, which is
why both keep their `ask` (never `allow`); `sandbox-lint` fails an excluded write
dispatcher that has lost its `ask` rule.

`vetted-op-tracker-batch-unprompted` is the one exception, and only by the adopter's choice.
It runs nothing but a checked manifest of private-tracker writes, on a tracker the forge confirms is private,
and only under a policy that sets `[approval] private_tracker_writes = "none"`,
so a project whose approved policy says `none` may move its rule from `ask` to `allow`.
`vetted-op-tracker-batch` never moves: it also runs `batch` policies, whose adopters asked for a prompt.
`sandbox-lint` accepts `ask` or `allow` for the unprompted dispatcher, fails it excluded with neither,
and treats `vetted-op-tracker-batch` like every other write dispatcher.
What `none` gives up is in [the batch design note](https://github.com/apache/magpie/blob/main/docs/designs/2026-11-26-vetted-ops-batch-tracker-writes.md#how-approval-maps-to-harness-prompts).

Every rule names the fixed path `~/.claude/magpie/vetted-ops`, not the
versioned plugin-cache directory. The plugin's `SessionStart` hook
([`hooks/link-stable-path.sh`](hooks/link-stable-path.sh)) advances that path on upgrade.
A session pinned to an older version leaves the newer link and the sandbox copy at
`~/.cache/apache-magpie/vetted-ops/current` in place.
Do not glob
the version instead (`…/magpie-vetted-ops/*/tools/vetted-ops …`): a `*` also
matches spaces, so it approves a command with extra `uv` options spliced in at
that position (`--with <any package>`, a second `--from`), and the exclusion
then runs it outside the sandbox. The fixed path is `Edit`-denied like the
catalogue it points at, and sits outside every `sandbox.filesystem.allowWrite`
root.

**The read dispatcher must never prompt.**
This is an imperative of the secure setup, not a tuning option: bulk skills call `vetted-op-read` from background gatherer agents, which cannot surface a prompt, so every prompt there is a silent denial and the sync returns partial results.
Beyond the rules above, that takes no `ask` rule that matches a `vetted-op-read` command, and `permissions.blockReadsOutsideWorkingDirectories` off in every scope, since the read block cannot check the literal `~` these commands spell.
The three `Edit` deny rules are required alongside: they are what makes the unprompted read safe.
Every rule spells the base as the literal `~/.claude/magpie/vetted-ops`, and so must every call: the agent-guard [`vetted-ops-spelling`](https://github.com/apache/magpie/blob/main/tools/agent-guard/README.md#guards) guard refuses an expanded home path or a checkout path and names the `~` command instead.
The setup skills install, verify and report drift on the whole shape; see [Read-only vetted ops never prompt](https://github.com/apache/magpie/blob/main/docs/setup/secure-agent-setup.md#read-only-vetted-ops-never-prompt).

The dispatcher must live where the agent cannot rewrite it — otherwise an agent
that edits `ops.py` has defeated the whole design. That is why it ships as the
`magpie-vetted-ops` **substrate plugin**: the installed plugin tree is not a path
the agent edits, and it sits outside every `sandbox.filesystem.allowWrite` root,
so sandboxed Bash cannot write there either.

The `deny` rules above are the other half, and the `allow` is not defensible
without them. Two surfaces define what the dispatcher may do — the operation
catalogue and the **policy**, which names the caller→operation grants. An agent
able to edit either one can grant itself the write access the wildcard `ask`
rules were removed for; adding an op to the catalogue and adding itself to a
caller list reach the same place.

Be clear about the asymmetry: the catalogue is protected twice (deny rules plus
the sandbox), the policy only once. The policy lives inside the adopter repo,
which is sandbox-writable by design, so a Bash-level write (`sed -i`, a heredoc)
is **not** covered by an `Edit`/`Write` deny. Every entry point, reads included,
acts only on a policy that is byte-for-byte your approved copy in
`~/.config/apache-magpie/vetted-ops/`, outside every writable root, so such a
write is refused until you approve the policy again; a harness that merges the
policy path's `Edit` deny into the sandbox's write-deny list, as Claude Code
does, keeps it from being written at all. Vendoring the
dispatcher itself into a repo the agent edits reduces it to the same single
layer.

### Codex native rules

Codex loads the plugin’s Claude-compatible `SessionStart` hook after hook trust review.
The shared stable path remains `~/.claude/magpie/vetted-ops`; no Claude runtime is needed.
Run `vetted-ops-codex-rules` from the installed tool to print the native prefix rules, an `allow` for `vetted-op-read` and a `prompt` for every other dispatcher under each supported launcher (absolute path only, never `~`), then review and install the output under `~/.codex/rules/magpie-vetted-ops.rules`.
Run `vetted-ops-codex-rules --hook` to print the Codex-only PreToolUse hook that rewrites a lone `vetted-op-read` call in the `~` spelling skills use to that path before the rules see it (cloud reads, writes and compound commands are never rewritten); review it and add it to `~/.codex/config.toml` — never to Claude Code, which reads its `allow` as a permission grant.
The renderer only prints; it never edits user policy.
Both supported launchers allow only `vetted-op-read` and prompt `vetted-op`, `vetted-op-tracker`, `vetted-op-tracker-batch`, `vetted-op-tracker-batch-unprompted`, `vetted-op-git`, `vetted-op-cloud` and `vetted-op-grant`.
Paths are absolute, with no version glob or general `uv` allow rule.

These native rules provide Codex’s approval path for networked reads; they do not create a sandbox exclusion or a file-write deny.
Keep the dispatcher outside writable roots and verify authentication through a permitted read.
The [Codex adapter](https://github.com/apache/magpie/blob/main/docs/adapters/harnesses/codex.md#vetted-operations) specifies install, verification, and remaining differences from Claude’s tamper protection.

## Tests

The `discussions-*` tests check policy-bound channels, caller grants, argument rejection, the installed tool path, child environment and successful-only `--save` behavior.
The adapter's own tests cover public visibility, contract results and complete nested pagination.
The [repository settings](#repository-settings) tests run every operation against recorded GitHub REST responses (`tests/recorded/repo-settings.json`), applying each `--jq` filter with `jq` as `gh` would, and check that malformed parameters and documents are refused before any call.
The `vetted-op-cloud` tests run on recorded CLI output with `subprocess.run` replaced: no write verb in any template, hostile parameters refused, the scope taken and pinned from policy (ARN account, service-account project, Azure tenant and subscription, listed storage targets), credential fields removed, the child environment limited to the dedicated configuration folders, with proxy and CA-bundle variables from the policy only and the CLI and `PATH` from safe directories only, and key-based logins (stored access keys, service-account key files, service principals) refused before any call.

```bash
uv run --project . python -m pytest
```

The suite asserts the properties above rather than the plumbing: hostile
parameters are refused, every builder produces a `gh` argv, the repo cannot be
influenced by a parameter, body files outside the workspace are rejected while
hostile body *content* passes through untouched, and a caller cannot run an
operation outside its manifest.

## Referenced by

- [RFC-AI-0002](https://github.com/apache/magpie/blob/main/docs/rfcs/RFC-AI-0002.md) — the layered agent-isolation posture.
- [`tools/spec-loop/specs/vetted-command-surface.md`](https://github.com/apache/magpie/blob/main/tools/spec-loop/specs/vetted-command-surface.md)
