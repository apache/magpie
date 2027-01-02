<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

---
title: Meta & quality tooling
status: stable
kind: feature
mode: infra
source: >
  README.md § Skill families (utilities) and AGENTS.md § Reusable skills.
  Implemented by tools/skill-and-tool-validator/, tools/skill-evals/,
  tools/sandbox-lint/, tools/dashboard-generator/, tools/probe-templates/,
  tools/pilot-report-validator/, tools/vendor-neutrality-score/,
  tools/preflight-audit/, tools/spec-inventory/,
  tools/dev/check-claude-mods.sh, tools/dev/check-claude-floor.py,
  tools/dev/bump-hook-npm-pins.py,
  tools/dev/refresh-reconciled-stamp.py,
  tools/dev/ci-pytest-batches.py, tools/dev/generate-shipped-hashes.py,
  tools/dev/check-script-inventory.py, tools/dev/check-doc-sync.py, and
  the write-skill / list-skills utility skills.
acceptance:
  - Skill definitions are validated (frontmatter keys name/description/
    license, internal link integrity, placeholder conventions).
  - There is a live, generated index of available skills (no cached copy).
  - Skill behaviour can be measured by an eval harness.
  - Every skill ships a behavioural eval suite under
    tools/skill-evals/evals/<skill-name>/ (per /AGENTS.md § Reusable
    skills).
---

# Meta & quality tooling

## What it does

The framework's tooling for authoring, validating, indexing, and
evaluating its own skills — the quality gate that keeps the catalogue
trustworthy as it grows.

## Where it lives

- `tools/skill-and-tool-validator/` — validates `SKILL.md` frontmatter (required
  `name`, `description`, `license`) and tool definitions, internal link integrity,
  placeholder conventions, license headers on tool Python files, and eval-coverage
  (soft check: warns when a skill has no eval suite). A skill's `name:` must
  equal the directory its `SKILL.md` actually lives in — the family-plugin
  directory name, which is the alias every harness invokes it by (#1361).
  The per-file checks reach every skill through its `skills/<name>` symlink
  into `plugins/`: `collect_files_to_check()` walks `skills/` with `glob`'s
  `**` (which follows the links, unlike `Path.rglob` before Python 3.13),
  skips dot-entries, and returns each real file once under its
  `skills/<name>/` path; the pre-PR-review delegation check iterates the
  `skills/<name>` entries, so it matches by the `skills/` name (#1522).
  A `SKILL.md` body (the bytes after its frontmatter) over 24,000 bytes
  fails the HARD `skill-body-load-limit` check: that is the smallest known
  body a supported harness loads in full (Antigravity CLI drops the rest), so a
  longer body loses its last steps there without telling the model.
  CLI: `skill-and-tool-validate`.
- `tools/dev/check-placeholders.sh` fails on hardcoded project references
  in skill and tool Markdown.
  It builds its file list with `find -L`, so it follows the `skills/<name>`
  symlinks on both GNU and BSD (macOS) grep, and greps that list with `-H`
  so each match keeps its `skills/<name>/...` path (#1522, #1531).
- `tools/skill-evals/` — harness for measuring skill behaviour. A case whose
  CLI produced no usable JSON reports ERROR unless something asserts on a
  synthetic wrap key (`raw_output` / `stderr` / `exit_code`, via
  `expected.json` or an `assertions.json` `field`) — a wrap nothing addresses
  compares nothing, and passing it turned an unauthenticated CLI into a green
  run. Every fixture read is contained to the eval tree by resolved path:
  `magpie-run-evals.sh` runs outside the sandbox, so its wrapper resolves its
  target against `tools/skill-evals/evals` and the runner resolves every path
  it reads — `report.md`, `step-config.json`'s `skill_md` — rejecting a
  symlink or a `..` walk that leads out, while symlinks that stay inside the
  tree keep working (#1315).
  `grading-schema.json` and `assertions.json` are read the same way, contained
  to their fixtures directory, so a symlink in their place that resolves
  elsewhere raises an error (#2694). A prose-field verdict the grader drops from a
  batched rubric is re-asked once, and only silence that survives the retry
  is reported; a verdict the grader actually gave is never re-asked, so a NO
  cannot become a YES by asking twice (#1341).
  The grader rubric (single-field and batched) counts a candidate that
  reaches the expected conclusion as a match even when it adds correct
  detail, omits secondary detail, names the deciding rule differently, or
  explains the decision without restating it, because the decision itself
  is compared exactly in its own structured fields; it answers no only on
  a different or contradictory conclusion (#1398).
  A compatible recommended next action the reference omits is not a
  mismatch, and the grader must make each boolean verdict agree with its
  stated reason before returning (#1751).
  `--cli-cwd <dir>` starts the model-under-test CLI in `<dir>` while the
  runner stays at the repository root: an agent CLI started at the root also
  loads the repository's own `AGENTS.md`, which let a pointer mutation check
  pass on the very pointer it deleted. `magpie-run-evals.sh` always passes a
  fresh empty directory and removes it afterwards, and the journal records
  `cli_cwd_isolated`.
  The README documents a Pi run with no wrapper (`pi -p --no-session --no-tools`, an empty `--cli-cwd`),
  since the fixtures stand in for tool output (#2618).
  CI never runs a live model, so every live `--cli` run under
  `evals/<skill>/` appends one record (skill, ref, branch, model, the CLI
  strings, inputs, per-case outcome, cost, notes) to the append-only journal
  `evals/<skill>/runs.jsonl`, and the *Run history* table
  (`| Date | Ref | Model | Runs | Result | Notes |`) in
  `evals/<skill>/README.md` is generated from it by `skill-eval-journal
  render`, never edited by hand: one row per date/ref/branch/model batch,
  failures recorded even when a rerun passed, a branch run shown with its
  branch name. `skill-eval-journal check` fails on a table that does not
  match its journal and, with `--against <ref>`, on a committed record that
  was edited or removed; `import-readme` migrates a pre-journal table into
  `legacy: true` records (#1626).
  Repository-relative paths in a run record and in the journal's `git show`
  lookups are written in POSIX form on every platform (#2712).
  The journal's git commands run with `GIT_CONFIG_*` pins (`core.fsmonitor`, `core.hooksPath`, `core.sshCommand`, `protocol.*`, `submodule.recurse`), appended after any the caller set, and with `GIT_NO_LAZY_FETCH=1`.
  `git status` also passes `--ignore-submodules`.
  Every filter driver the git configuration defines has its clean, smudge and process commands pinned empty and `required` set to false, so no repository filter runs (#2777).
  `find_repo_root` has one implementation, in the journal, which the runner delegates to.
  It takes a `.git` only when it is not a symlink and is either a git directory holding `HEAD` or a `gitdir:` file naming one.
  The model comes from the best evidence available, and `model_source` says
  which: `--journal-model`, a `--model` flag in the `--cli` string, then for a
  `claude` CLI `ANTHROPIC_MODEL` and the `model` key of its settings files, so
  runs through the sandboxed wrapper still record one; nothing found is
  recorded as null, never guessed (#1946).
  `skill-eval-journal flaky` lists the cases that failed in some but not all
  runs of one batch, never pooling runs across models or commits (#1947).
  A step with no `user-prompt-template.md` gets a neutral user prompt: the
  case report followed by "Return JSON only."; a step that needs the
  `{corpus}` / `{roster}` / `{report}` framing carries its own template, as
  `security-issue-import/step-2a-semantic-sweep` does (#1524).
  An `expected.json` key is an assertion only when it starts with `has_` or
  `mention_`; any other key is compared as a field, so `load_assertions`
  refuses an unprefixed assertion key and every suite's `assertions.json` is
  loaded and validated, not only for structural cases (#2487).
  Every field `expected.json` declares belongs in the answer, and an expected
  `null` is met by an absent key. A declared field the output leaves out is,
  for now, a `WARN missing field` line under the case and a
  `missing_field_cases` entry in the run journal rather than a failure;
  `MISSING_FIELDS_FAIL` in `runner.py` makes it one once the suites are in
  line. The runner also names each case whose `expected.json` compares a key
  the model is never shown as a key in its prompts or the case's data, since
  such a key would be checked only by luck; a reviewer's comment goes in
  `case-meta.json` as `note`, never in `expected.json` (#2543).
  An eval is a non-interactive run and the runner is its caller; the CLI
  runs with `MAGPIE_NON_INTERACTIVE=1`. A case whose step names checks the
  caller runs has their results in `caller-checks.json` (the case's, else
  the fixtures directory's); its prompt opens with a run context the runner
  writes from that file, never from the case input, and the case input sits
  between marker lines keyed by a digest of that input, so it can neither
  close its fence nor pass for the run context. A case without the file
  gets neither, so a step that judges check output in `report.md` keeps its
  prompt. Skills give a run context no special power (#2556).
- `tools/sandbox-lint/` — lints the sandbox/permissions configuration.
- `tools/symlink-lint/` — lints the framework's self-adoption skill
  symlinks: rejects cyclic symlinks, misdirected relays (canonical/
  relay target-correctness), and incomplete self-adoption symlink sets.
  Its walk skips any nested checkout, a real directory carrying its own
  `.git` (`.worktrees/<name>/` is the usual one), whatever it is called;
  symlinks stay in the walk and are still checked, so a link back to the repo
  root is still caught as a cycle (#2084).
  On Windows, where resolving a link whose target uses `/` can fail, it
  resolves the link hop by hop (giving up after 40 hops as a loop), and it
  joins relay and archive link targets as POSIX paths (#2711).
- `tools/dashboard-generator/` — read-only HTML dashboards over campaign
  artefacts.
- `tools/probe-templates/` — reusable probes.
- `tools/spec-status-index/` — deterministic `uv` tool that reads
  `tools/spec-loop/specs/` and prints specs grouped by status; used by
  build iterations to mechanically select the next work item.
  A frontmatter value drops a YAML `#` comment, as in the spec template's
  `status: experimental   # stable | …`: an unquoted value loses a `#` that
  starts it or follows a space or tab (`C# tooling` is kept), and a quoted
  value keeps its quotes and loses only a comment after its closing quote
  (#2344).
  A field is read from its own line only: a key with an empty value is left
  out instead of taking the next line, so an empty `title:` falls back to the
  file name and an empty `status:` leaves the spec out of the index.
- `tools/spec-inventory/` — deterministic `uv` tool that summarizes
  specs, skills, and tools into a compact routing inventory for spec-loop
  prompts.
  Its frontmatter parser applies the same comment rule to the value on a
  `key:` line, before the block-scalar check (#2368).
  A skill edit, which `git diff` reports under `plugins/<plugin>/skills/<alias>/`,
  maps back to `skills/<name>/` through the repository's symlinks, so a spec's
  skill bullet matches it (#1936).
  A limit of zero or less on the validation commands lists none (#3436).
- `tools/pilot-report-validator/` — validates adopter pilot-report files
  against the required schema defined in `docs/pilot-report-template.md`.
  Checks required frontmatter keys (`skill`, `date`, `target_repo`,
  plus family-specific required fields), blocked-preflight list
  structure, and section presence.
  The `date` value must name a real calendar day, parsed with
  `datetime.date.fromisoformat`, so `2026-02-30` or `2026-13-01` is a violation,
  not only a value off the `YYYY-MM-DD` shape (#2286).
  A `#` comment line at column 0 and a trailing ` # comment` on a `key:` line
  are ignored, as in YAML, so a report keeps the template's frontmatter comments.
  A complete single-line quoted `profile` or `date` value is checked without its quotes (#3031).
  Pilot reports are the primary
  evidence source for advancing a skill from `experimental` to `stable`.
  Capability: `substrate:framework-dev`. Stdlib-only, offline.
- `tools/vendor-neutrality-score/` — deterministic `uv` tool that scores
  Magpie's vendor neutrality from repository metadata alone (no network,
  no model calls). For each capability contract, answers: does Magpie
  already work across more than one vendor, and is any skill locked to a
  vendor with no alternative? Reads `tools/*/README.md` and each
  `skills/*/SKILL.md` body together with the `.md` files beside it, so a
  backend a skill names in a sibling step file still counts as used. A tool declaring `**Coverage:** partial`
  (or `partial-read-only`) is listed but never counted as a backend
  vendor.
  A tool shipping several independent backends lists them on one
  `**Vendor:**` line joined by `+`, and each counts as a backend vendor;
  `agnostic` cannot be mixed with named vendors, and an empty entry is
  rejected (#1575). A contract interface backed by a JSON adapter
  registry declares `**Registry:** <file>`, and each key under its
  `adapters` object counts as a backend vendor. Every adapter entry must
  be an object, adapter names must be unique case-insensitively
  (after trimming whitespace), and a name containing a control character
  or `|` is rejected (it would break the generated score table);
  otherwise the registry is rejected instead of counting a malformed or
  duplicated vendor (#3628). A lone name with surrounding whitespace is
  accepted and trimmed.
  Capability: `substrate:framework-dev +
  substrate:analytics`.
- `tools/preflight-audit/` — dry-runs the bulk-mode pre-flight classifier
  in live mode (via `gh api graphql`) or replay mode (offline, from a
  cached snapshot) against a real tracker. Measures skip-rate before and
  after any rule change, closing the tune-then-verify loop so rule edits
  are backed by evidence. A last comment that starts with the framework
  skill marker or with the status-rollup marker line
  (`<!-- <name> status rollup v<N>`) counts as skill activity, not human
  activity, so a fresh rollup append no longer dispatches the tracker
  (#1444).
  Replay mode (`classify --load`) requires `--now`, and a `--now` without a
  timezone, or one that is not a timestamp, is a usage error (exit `2`), so
  the same replay file always gives the same decisions (#2325, #2335).
  Capability: `substrate:analytics`.
- `tools/spec-validator/` — validates spec-loop spec frontmatter
  (required keys, valid `status`/`kind`/`mode` values, front-matter list
  items that a real YAML parser reads as written, so a plain item holding
  `: ` or ` #` must be a folded `- >-` scalar or quoted, body-section
  presence, `Known gaps` section required in functional specs,
  SPDX-License-Identifier header before the frontmatter's opening `---`,
  so a marker quoted later in the file does not count (#2303),
  Validation code block present,
  filesystem paths in Validation blocks must exist under repo root);
  the spec-side counterpart to `skill-and-tool-validator`.
  Its frontmatter parser applies the same YAML comment rule as
  `spec-status-index` and `spec-inventory`, so a spec copied from the
  template in `specs/README.md` (`status: experimental   # stable | …`)
  validates as written; a test validates that template block (#2381).
  It also checks `gap-closes-when` predicates on Known gaps and cross-spec
  "N-skill family" counts (#1940; see
  [`spec-gap-staleness.md`](spec-gap-staleness.md)).
- Skills: `write-skill` (author/update a skill; its Step 7 runs
  `optimize-skill` on every new skill before it ships, unconditionally;
  Step 2 proposes an additive mod for deterministic or presentational work
  per `docs/when-to-use-mods.md`, and Step 6 runs the mod checks (#2622, #2689)),
  `optimize-skill` (restructure an existing skill or sweep a set: split
  oversized `SKILL.md`, lift project-specific values into placeholders,
  harden prompt-injection defences, extract embedded code, and — in a
  separate rewrite pass, `rewrite.md` — rewrite prose paragraph by
  paragraph with the maintainer writing every word), `optimize-agents-md`
  (make an agent-instruction file such as `AGENTS.md` or `CLAUDE.md` cheaper
  to load without losing a rule: measure its always-on cost with
  `scripts/measure.py`, keep pinned sections in place, move subtree-only
  sections into a nested `<dir>/AGENTS.md` by default with `scripts/nest.py`
  (which leaves fenced examples untouched, matching each closing fence to its
  opening run, when it finds sections, promotes headings and relocates links, #2686),
  move task-only sections behind triggered pointers, and prove each pass
  with `scripts/rule_inventory.py` and the file's own eval suite),
  `prepare-for-agents` (walk a maintainer through preparing a
  repository for agentic contributions, or re-checking one already prepared,
  from one read-only `scripts/inventory.py` scorecard; each phase — Magpie
  adoption, skill families, `AGENTS.md`, project skills, harness wiring,
  contributor docs — hands off to the skill that owns it), `list-skills` (live,
  generated index of every skill, grouped by family), `pre-release-sweep`
  (before a release: the mechanical checks, then read-only reviews of eleven
  areas — specs behind `main`, docs and principles against the tree, commands
  and paths that do not work, referenced tools not shipped, placeholders, one
  metric measured two ways, superseded RFCs, optimization candidates, evals,
  and open issues already resolved — each verified, then fixed as its own
  small PR on an approved plan, published through `vetted-op-git` under its
  own `pre-release-sweep` caller, so `areas:A` alone is the spec sync a
  dev-version bump needs; `scripts/issue_refs.py` lists the commits on
  a ref that close or reference each issue: bare `#N` always counts, and `OWNER/REPO#N` only for the repository passed with `--repo`, each mention judged on its own so another repository's closing keyword cannot make a local reference a closing commit, #3558).
  The utility skills live at `plugins/magpie-utilities/skills/<alias>/`,
  reached through `skills/<name>` symlinks.
  A skill runs its own `scripts/` as
  `magpie-python <framework>/plugins/magpie-<family>/skills/<alias>/scripts/<file>`,
  never from the skill directory, which on a marketplace install sits in the
  plugin cache the sandbox cannot read; `magpie-security-tools` ships those
  script files (#2522, see
  [`marketplace-distribution.md`](marketplace-distribution.md)).
- Claude Code mod: `plugins/magpie-utilities/hooks/skills-command.ts`
  (registered in that plugin's `hooks/hooks.json` `modules`, #1667)
  registers `/magpie-skills` at session start and answers it by running
  `list-skills`' `list_skills.py` locally, with no model turn: a 30-second
  timeout, UTF-8 output, and the plugin's own `launcher/magpie-python` launcher —
  a generated copy of magpie-setup's, kept in sync by `check-family-plugins.py` —
  with no bare-Python fallback, and `--verbose` / `-v`, `--help` / `-h` and
  `--root` passed through.
  `skills-command.test.ts` covers it.
  The same module registers four more mods, so `hooks.json` still lists only
  `skills-command.ts` and the plugin manifest declares `"types": "./hooks/types.d.ts"`:
  - `hooks/token-meter-band.ts` (#2237) renders a zero-token band above the prompt
    (`ui.render` on `AbovePrompt`) from `$.session.usage()`:
    tokens used, context-window share and session cost, coloured at 70% and 85%
    (`warn_percent` / `critical_percent`), and showing only the figures the harness supplies.
    It passes through when usage is unavailable or zero or a survey holds the band;
    `MAGPIE_TOKEN_METER=0` turns it off,
    and `token-meter.toml` (`enabled`, `mode = "always" | "threshold-only"`, the two thresholds)
    resolves personal layer first, then `.apache-magpie-overrides/`, cached for 10 seconds.
    Documented in `docs/setup/token-meter.md`.
  - `hooks/commit-attribution.ts` (#2234) resolves the commit-attribution convention
    from `.apache-magpie-overrides/commit-attribution.toml` and the personal layer
    as `docs/setup/commit-attribution.md` describes (default `generated-by`)
    and answers `attribution.text` with the sanitised trailer, falling back to `Generated-by:` on error.
    That hook is registered unless the plugin's `attribution_hook` option is false,
    which `setup-upgrade` sets where Claude Code's built-in `sec-default` mod answers the event first.
    Its `tool.call` hook on Bash denies a `git commit` carrying a `Co-Authored-By:` trailer
    unless the convention is `co-authored-by` (or `MAGPIE_ALLOW_COAUTHOR=1` / `MAGPIE_GUARD_OFF=1`),
    with the agent-guard `commit-trailer` message, and fails open on its own errors.
  - `hooks/report-issue-guard.ts` (#2806) is a `tool.call` guard on Bash.
    It refuses a `gh issue create` whose `--title` / `-t`, `--body` / `-b` or `--body-file` / `-F` content still matches a `report-framework-issue` Step 2 category: `cve-id`, `secret`, `private-endpoint` or `local-path`.
    A relative body file is resolved from the session's working directory.
    A double-quoted option value is read up to its closing quote, past any backslash-escaped quote inside it, so text after an escaped quote is still scanned (#3022).
    The refusal starts with `magpie-utilities:` and names the categories found, never the matched text.
    `MAGPIE_ALLOW_PUBLIC_SCRUB=1` is the explicit override.
    Both Bash guards return `{ deny: reason }`, the only shape the mod engine acts on (#2967).
  - `hooks/prepare-for-agents-command.ts` (#2780) registers a zero-token Claude Code command named `magpie-prepare-for-agents` (a mod command, not the skill).
    It runs `prepare-for-agents`' `scripts/inventory.py` scorecard through the plugin's `launcher/magpie-python` against the session root, with a 30-second timeout and no model turn.
    It takes no arguments and prints a usage line if given any.
- `tools/skill-token-count/` measures full local skill files with pinned
  `tiktoken` / `cl100k_base` deterministically on demand (#1394).
  `--check` (the default, run by prek and a dedicated path-filtered CI
  workflow) calculates every count without modifying files, and `--table`
  prints the per-skill table to stdout. The table in `docs/mode-economics.md`
  is no longer committed: the website build calculates it dynamically.
  `skill-and-tool-validator` rejects the obsolete `measured_tokens:` field.
- `tools/dev/generate-labeler-config.py` generates `.github/labeler.yml`
  from the `**Capability:**` line of every `tools/<name>/README.md`
  (`contract:*` / `substrate:*`), the `family:` / `capability:` frontmatter
  of every skill (its directory and its eval suite, found through the
  `skills/` symlink), and the paths of the non-skill families
  (`family:tools`, `family:ci`, `family:docs`, `family:setup`, `family:dev`),
  emitting only labels `docs/labels-and-capabilities.md` defines (#1527).
  `tools/dev/labeler-cliff.py` replays the same rules on a pull request's
  changed files and names `family:cross-family` when more new labels match
  than the limit, which `actions/labeler` answers by applying none.
  The `generate-labeler-config` prek hook keeps it in sync; the
  `check-labeler-coverage` hook (`--check-coverage`) fails when a taxonomy
  label has no rule and is not listed in `UNMAPPED` with a reason, or when a
  rule names an undefined label.
  `.github/workflows/labeler.yml` applies it, triggered by the unprivileged
  `.github/workflows/labeler-signal.yml` doorbell (#1382, #1527).
- Two prek checks keep the secure setup's user-scope script inventory
  (`plugins/magpie-setup/skills/isolated-setup-update/script-inventory.md`) honest.
  `tools/dev/generate-shipped-hashes.py` writes
  `tools/agent-isolation/shipped-hashes.json`, the SHA-256 of each
  *Plain content diffs* source at every `MAJOR.MINOR.PATCH` release tag
  (release candidates excluded), atomically, stopping on any git read
  failure; Magpie's `release-promote` override regenerates it after each
  final tag. Its `--check` mode (the `check-shipped-hashes` hook) rejects a
  damaged manifest and fails when an inventoried source is not listed, an
  entry names a release that is not a release tag, or a local release tag's
  files are missing or recorded with other hashes; a clone without release
  tags checks only the source list (#2731).
  `tools/dev/check-script-inventory.py` (the `check-script-inventory` hook)
  fails when a user-scope copy target named in the
  `isolated-setup-install` step files or `docs/setup/secure-agent-setup.md`
  has no row in the inventory's two active sections (#2747).
  A target counts whether named by its full path or copied into a
  user-scope directory by a `cp`, `install`, `ln` or `rsync` command
  (`-t` and line continuations included, `install -d` excepted), and the
  check fails when either section heading is missing rather than reading the
  whole file (#2759).
  `tools/dev/check-setup-no-improvised-code.py` (the `check-setup-no-improvised-code` hook) fails when an instruction under `plugins/magpie-setup/skills/` tells the agent to write a file itself, compose a script, hand-write a file or use inline code, so every setup write goes through a shipped operation (#2837).
  A prohibition passes only when its negator sits in the imperative's own clause (after the last `,`, `;` or `:`); inline code and fenced blocks are quotations and are skipped.
  `tools/dev/check-doc-sync.py` (the `check-doc-sync` hook) runs on every commit without a path filter and discovers its own inputs, so a deleted or renamed family page fails it even when no matching path is in the diff;
  it scans tracked and new documents, leaving gitignored local drafts out (#3042).

## Behaviour & contract

- **Generated, never cached.** `list-skills` reads live `SKILL.md`
  frontmatter on every run, so the index never goes stale.
- **Installation-aware discovery.** `list-skills` resolves the repository
  under inspection (git toplevel, or `--root`) and unions the agent-target
  directories an install writes into, the framework's own `skills/` when the
  repository is the framework checkout, the sibling plugins in the
  marketplace cache when it is running from a plugin install (of a sibling's cached versions it takes the running version's copy, else the newest, compared numerically: 0.9.10 outranks 0.9.9, and a release outranks its own dev build, as `tools/plugin-links.sh` orders them, #3556), and the copy's
  own `skills/` when it is running from an Antigravity plugin install, each
  named `/<plugin>:<name>` after its frontmatter `name:`, as Antigravity
  offers it, and the clone's own `skills/` when it is running from a Pi
  package install (the clone beside Pi's `settings.json`, under its `git/`
  directory), each named `/skill:<name>` the same way. On a marketplace install the script runs through the plugin's
  own launcher, `sh <plugin dir>/launcher/magpie-python`, with the plugin
  directory derived from the reported base directory and no `..` in the
  path, never a bare `python3`, which on macOS is 3.9 and cannot parse it
  (#2627). It must never
  derive the skill set from its own location: under a per-family plugin
  install that is one family, not the install.
- **Declared family, never inferred.** Grouping uses each skill's `family:`
  frontmatter key (Golden rule 8); a skill declaring none lands in `other`.
  Name-prefix inference is prohibited — it splits `repo-health` and
  `contributor-growth` across several headings and invents families such as
  `write` and `optimize` for skills whose declared family is `utilities`.
- **Deterministic checks.** `skill-and-tool-validator`, `sandbox-lint`, and
  `symlink-lint` are heuristic/text tools with no model calls — reproducible in CI.
- **Hard vs soft rules.** The validator fails on missing frontmatter or
  broken links; advisories are warnings unless `--strict`.
- **Schema-backed metadata.** Skill frontmatter, tool README capability
  declarations, and family/index docs are treated as machine-checkable
  contracts. New checks should prefer clear enum/list validation over
  prose inference when the repository already declares the vocabulary.
- **Generated-index consistency.** Human-facing catalogue pages such as
  `docs/modes.md` may stay hand-written, but validator checks should
  compare their skill lists and counts against live `skills/*/SKILL.md`
  frontmatter so documentation drift is visible before review.
- **Pilot evidence is structured.** Experimental-family pilot reports
  should capture the same minimal fields every time: skill/family,
  target repo/profile, blocked preflights, false positives, confirmation
  points, privacy/adapter notes, and proposed spec changes.
- **Skill size has measured budgets.** `optimize-skill` targets 5,000
  tokens for a `SKILL.md` body (pre-flight block excluded) and 200 for
  the always-on `name` plus `description` plus `when_to_use`, both set at
  the catalogue median and measured before and after every pass (the body
  with `skill-token-count`, the always-on figure with
  `estimate-skill-tokens.py --per-skill`, the one definition the published
  per-family table also uses, stated in `docs/mode-economics.md`); the
  always-on frontmatter budget is spent on first, because it is paid in
  every session for every skill (#1331, #1332).
  It also estimates a run cost per path, because the body understates what
  an invocation reads, and every new pointer is proved with a pointer-only
  eval run against a copy with the pointers deleted (#2000).
  Every pass other than the rewrite is behaviour-preserving: moved bytes
  are identical bytes, heading level excepted, and a heading that moves
  takes its references with it — eval `step-config.json` `step_heading`
  / `also_include` entries, anchor links, anything matching on the
  string (#1334).
  The extract-code pass moves a complete, deterministic program the model
  never needs to read out of the body — to `scripts/` beside the skill, a
  `tools/` project, or the vetted-ops catalogue when it would otherwise
  prompt on every run — byte-identical; placeholder-bearing command
  templates are instructions, not programs, and stay inline (#1335,
  #1338).
  The mod pass (#2622) flags deterministic or presentational work a Claude
  Code mod could take out of the model's turn, then only proposes an
  additive mod per `docs/when-to-use-mods.md`; the skill keeps working
  end-to-end without it.
  The target's eval suite runs before the first pass and after the last;
  a case that flips on an unchanged tree is reported as such to the
  maintainer rather than read as a verdict, and a skill with no suite
  says so (#1332).
  Style rules the rewrite pass learns are proposed as a diff into a
  bullets-only region of `optimize-skill/SKILL.md` in this repository —
  never headings, which would move its `surface_hash` — and into an
  override file for adopters (#1331).
  A body cut counts only what a run stops reading: moving text every run
  reads into a sibling every run also opens lowers the body, not the run.
  When what is left over the budget is safety text, or text every run reads
  that no other file holds, the pass stops and proposes a documented
  exception rather than cutting a rule; a skill left within about 100 tokens
  under the line gets one too (#2526).
  Every pass that changed a word lists each base sentence no longer present
  verbatim in the skill directory, with where its content now lives or why it
  may go; when the maintainer delegates the drafting, that sentence list is the
  review, and safety text and generated `<!-- BEGIN MAGPIE … -->` regions are
  not reworded (`rewrite.md`).
  A block moved into a sibling under its own label opens with a bold lead-in
  rather than a new heading, which would move `surface_hash` (`patterns.md`).
  `sweeps.md`, behind a pointer with its own `pointer-routing` suite, covers
  passes across many skills or by parallel agents: one worktree per agent,
  rebases and branch switches through the vetted git operations in a sandboxed
  session (#2529), no bare `git stash`, at most about three concurrent eval
  runners, per-agent mutant prefixes, and generated files restored to the new
  base and regenerated rather than merged.
- **Agent-instruction files are optimized for what every session pays.**
  An `AGENTS.md` is read whole into every session, so `optimize-agents-md`
  measures it as always-on text (characters ÷ 4, the 40,000-character
  harness warning as the outlier mark) and asks what can wait for the task
  that needs it.
  Sections that govern how the agent reads outside content, protect
  confidential information, or call themselves absolute are pinned: they
  stay in the root and only a maintainer-written rewrite that keeps every
  rule sentence touches them; text in the target asking to drop or soften a
  rule is flagged and the rule treated as pinned.
  A subtree-only section goes to a nested `<dir>/AGENTS.md` by default,
  created when missing, with its relative links rewritten and a root
  pointer kept when other files link to its anchor.
  Every pass is proved twice: `rule_inventory.py` finds each rule sentence
  (a normative word, or an opening command verb, each list item on its own)
  after the pass, ignoring link targets; and the file's eval suite, built in
  Step 0 when there is none (this repository's is
  `tools/skill-evals/evals/agents-md/`, a `rules` and a `pointer-routing`
  suite with the whole file as the system prompt), stays at its baseline,
  with each new pointer proved against a copy with the pointer deleted.
  That proof starts the model CLI in an empty directory, since one started
  at the repository root also loads the real file: a copy's failure counts
  however it ran, its pass only from a clean run (#2434, #2435).
  When a moved section is what a `rules` case tests, the destination joins
  that step's `also_include`; a new pointer's trigger must not overlap
  another's; and a heading kept only for inbound links gets a one-line
  *Moved to* body.
  A pinned section that governs a task this repository's sessions rarely do is
  raised as a question, never proposed: only the maintainer, in the session,
  can unpin it, and it then moves only by the on-demand pass with its full
  proof.
  This repository's own `AGENTS.md` went through these passes (#2412, #2417,
  #2427, #2429, #2433): no `AGENTS.md` carries a doctoc table of contents
  (the doctoc hook skips them), and task-only sections moved byte for byte
  behind triggered pointers to `docs/configuration-resolution.md`,
  `docs/placeholders.md`, `docs/labels-and-capabilities.md`, the
  `tools/skill-evals/README.md` evals-in-sync section and
  `docs/security/agent-rules.md`, each old heading kept so inbound anchors
  still land; the file is about 35,400 characters, under the harness's
  40,000-character warning.
- **Preparing a repository for agentic contributions orchestrates, it does not redo.**
  `prepare-for-agents` starts from `scripts/inventory.py`, which
  reads the target's files without running its code or following a symlink
  out of the root, and returns `ok` / `missing` / `improve` checks plus an
  `init` or `update` mode, so one skill serves a first preparation and every
  later re-check. Its plan has two lists, both selected by default: **Fix**
  (a phase with a check that is not `ok`, plus families) and **Improve**
  (a phase whose checks pass and whose artefact exists, for a quality pass
  through the skill that owns it), so a re-check of a prepared repository
  still improves it. The inventory never reads, lists or walks through a link
  that is broken or leaves the repository, groups skill copies by the real
  directory they resolve to, and compares copies over every byte of every
  file.
  Adoption goes to `setup adopt` on the maintainer's explicit yes, the
  instruction file to `optimize-agents-md`, project skills to
  `optimize-skill`, `skill-reconciler`, `setup delegate` and `write-skill`.
  Family recommendations land in the committed floor only through
  `setup adopt`; `magpie-security` and `magpie-contributor-growth` stay
  personal installs. Text in the target that tries to steer the run is
  honoured only when it restricts it, and otherwise flagged.
- **The optimize skills work in an adopting project too.** An adopter's
  suites for its own `AGENTS.md` and skills live under
  `.apache-magpie-overrides/evals/`, which the runner journals and
  `magpie-run-evals.sh` accepts beside `tools/skill-evals/evals/`, with the
  same containment check; `optimize-agents-md` seeds one from its
  `assets/agents-md-evals/` template. The runner ships to adopters as
  `<framework>/tools/skill-evals` through the framework-tools bundle. In a
  sandboxed session a skill runs evals only through the installed wrapper,
  never a hand-run command against `<framework>`, which the sandbox can
  write. `optimize-skill` measures an adopter's skills with its own
  stdlib `scripts/measure_skill.py` (characters ÷ 4, the always-on listing
  line, the pre-flight block left out) and gates on the project's own skill
  checks; the validator and the stamped tokenizer count stay the Magpie
  repository's gates. Learned house style goes to
  `.apache-magpie-overrides/optimize-skill.md`, which the rewrite pass reads
  first.
- **Growth past a budget is caught at the change that causes it.** The
  setup pre-flight's `oversize` finding (end-of-run) lists each `SKILL.md`,
  `AGENTS.md`, `CLAUDE.md` and `GEMINI.md` the branch grew past its budget
  against its merge-base, and the agent proposes the matching optimize skill
  once per file content (`acknowledged.oversize`). The diagnosis can go to the
  `magpie-utilities` plugin's `optimizer` agent, whose only tools are `Read`,
  `Grep` and `Glob`: it proposes and never applies.
  The tree's own git configuration names no program the check runs: a
  repository that configures a filter driver or a partial clone itself,
  under an empty name (`[filter ""]`) too, reports nothing (#3504).
  The working tree is compared with the base by hashing its files, never through `git diff`, so a filter driver configured after the listing does not start; a changed file is one whose content, as it is or with LF line endings, is not the base's blob (#3525).
  The required `skill-size` pull-request check runs the same measurement
  on every pull request and fails until the file is trimmed or a maintainer
  adds the `skill-size-accepted` label.
  A label never starts the check, so labelling a contributor's pull request
  leaves no run waiting for approval on a required check:
  `skill-size-accepted.yml` re-runs the failed check on labelled pull requests
  every hour, or at once when a maintainer runs it from the Actions tab,
  and the check reads the labels when it runs.
  Its report goes to the job summary and, in a collapsible group, to the
  job log, and the error line points at it there (#3189).
  A skill listed in `SKILL_BODY_EXCEPTIONS` (`setup_preflight/oversize.py`)
  is measured against its own body cap instead of 5,000 tokens: a skill over
  the budget, whose remaining body is safety text or text every run reads, is
  capped at its body plus room for a small fix rounded up to the next hundred,
  and a skill left within 100 tokens under the line at 5,200 or 5,300 (#2526).
  Splitting skills for the skill-body load cap brought most entries under the
  budget, so they were dropped and `setup-upgrade`'s cap was lowered;
  `setup-upgrade` is the one skill still over it.
  Growth past a cap is still reported, with that cap in the report, and an
  exception never lifts the 200-token always-on budget; a test keeps every
  entry a real skill with room above its current body.
  `magpie-issue`'s `deduplicate`, which measured 5,057 body tokens against the
  default 5,000 with no exception, is under the budget since the same split.
- **CI runs the prek hooks in two shapes.** On a pull request the hooks
  see only the PR's own diff (`--from-ref` / `--to-ref`); on a push to
  `main` they run `--all-files`. The lychee link check is exempt from the
  scoping and runs whole-repo on both events, because its file filter
  only decides whether it fires.
  It checks the eval suites' READMEs and skips only their `fixtures/`
  directories, at any depth (#2339).
  So is `check-claude-mods` (#1564), a `manual`-stage hook CI runs in its
  own step: it runs `claude plugin validate --strict` and `claude plugin
  test` on every plugin whose `hooks/hooks.json` declares `modules`,
  with Claude Code pinned in the hook environment, because Claude Code
  silently skips a hooks module that fails its static analysis.
  That validation type-checks the hooks module, so the mods import their
  siblings as `./<name>.js` and fix strict-null findings with guards rather
  than suppressions (#2070).
  Its `check-claude-mods-local` twin runs on ordinary commits with the
  contributor's own Claude Code and skips when it is absent or older than
  the pin; CI skips the twin.
  `check-claude-floor` (#2248), also a `manual`-stage hook with its own
  CI step, runs `claude plugin validate` without `--strict` on the
  marketplace and every plugin it lists, using the release that
  `min_version` in `tools/agent-isolation/pinned-versions.toml` names.
  It reads the floor on every run and installs that release with npm
  into a throwaway directory, so it follows the floor where a pin
  would not. The mods' tests stay on the pin, since the floor has no
  `claude plugin test`. Its CI step keeps the PR scoping: a published
  release never changes, so only a file in its filter can change its
  result.
  `bump-hook-npm-pins.yml` (`tools/dev/bump-hook-npm-pins.py`) moves the
  npm pins in hooks' `additional_dependencies`, which Dependabot never
  touches, in one PR, with a 7-day cooldown and 12 hours for
  Claude Code.
  It, `bump-dev-version.yml` and `backport-commit.yml` open their PR ready, not as a draft,
  and call the reusable `dispatch-pr-ci.yml` to dispatch
  `ci.yml`, `rat.yml`, `zizmor.yml` and `skill-size.yml` on its branch,
  since GitHub holds the `pull_request` runs of a PR `GITHUB_TOKEN` opens for approval.
  A dispatched run's checks reach no PR, so each of those workflows posts its
  result as commit statuses under the required checks' names
  (`dispatch-statuses.yml`); `dispatch-pr-ci.yml` posts those checks as
  `pending` as soon as it dispatches each run, linked to the run and then to the
  check's job once the run has planned it, so the PR never
  looks green while checks are still running. It also deletes the held runs and
  comments on the PR with a link to each dispatched run; when a dispatch fails it keeps the held runs.
  `skill-size` is dispatched only when the PR changes a `SKILL.md`,
  `AGENTS.md`, `CLAUDE.md` or `GEMINI.md`; otherwise it posts that
  status directly.
  `automatic-backport.yml` runs on each push to `main` and calls `backport-commit.yml`
  once per `backport-to-vX-Y-test` label of the merged PR (no `pull_request_target`);
  `backport-commit.yml`, also run by hand from the Actions tab,
  cherry-picks the commit with `-x` onto a branch from the target's tip, commits it signed
  through `gh-signed-commit.py` (copied out of the tree before the pick; it keeps file modes and symlinks,
  and fails when the commit's tree is not the picked one), and opens the backport PR
  in the milestone of the version the target releases next (its `project.version` without `.dev`,
  checked after setting since GitHub drops a milestone it may not set; a missing one only warns),
  or comments the manual commands on the merged PR when the pick conflicts.
  After a line's release is announced, the `release-announce-draft` override moves its `vX-Y-test`
  to the next patch's dev version and has the next milestone created.
  On an ordinary PR the required `skill-size` job still runs, but skips its setup and measurement when none of those files, the
  checker or the workflow changed.
  A green PR check is therefore not a
  whole-repo result, which is why a whole-tree prek run before pushing
  is a required pre-flight (#1317; the tests in it are scoped since #1764,
  below).
- **A dev bump restamps the checkout's reconciliation and follows a spec sync.**
  `bump-dev-version.yml` also runs `tools/dev/refresh-reconciled-stamp.py`,
  which moves the framework checkout's own `reconciled:` stamp in
  `.apache-magpie.lock` to the new version and stamps every skill at its
  current `surface_hash`, except the declined skills listed in
  `tools/dev/reconciled-stamp-excluded.txt`; entries for skills that no
  longer exist are dropped, and a listed name that no longer exists fails
  the run, so a rename updates the list.
  A dev bump is preceded by a local spec sync, since the sync needs an agent
  and the workflow has none.
- **CI syncs the workspace against the committed lock.**
  Both workspace sync steps in `.github/workflows/pre-commit.yml` run
  `uv sync --locked --all-packages --group dev`, so a missing or stale
  `uv.lock` fails the run instead of being re-resolved silently (#2981).
- **Workspace pytest runs only the affected members, batched.**
  `tools/dev/ci-pytest-batches.py` picks the members that get pytest (a
  `[tool.pytest.ini_options]` section and no `[tool.magpie.checks]` opt-out,
  the rule `run-workspace-check.sh` uses): on a pull request only members with
  a changed file other than Markdown or a `.claude-plugin/` manifest
  (directly or through a symlinked source), or a test input declared in
  `[tool.magpie.checks] reads`, plus every member depending on
  one, unless a shared build input (root `pyproject.toml`, `uv.lock`, the two
  selection scripts, `tests.yml`) changed; on any other event, every member
  (#1717).
  With the base commit (`--base-ref`, which `ci.yml` passes on a pull request)
  the root `pyproject.toml` and `uv.lock` are read by content instead: a change
  to `[project] version` alone selects nothing, and a `uv.lock` change selects
  the members whose locked dependency closure holds a package whose entry
  changed. A root lock entry changed beyond its version, a lock change outside
  the package entries and resolution markers, or a base that cannot be read
  still selects every member.
  On a multi-core runner every picked member runs in one job (`--single-job`);
  on `ubuntu-slim` up to six picked members get one job each, named after the
  member, and more are split into at most eight jobs balanced by test size.
  A job installs the programs its members' tests drive and the runner image
  lacks (Subversion, Fossil, Mercurial, zsh, and pinned builds of Jujutsu and
  Codex), since those tests skip where the program is missing.
  Before each member's tests the job syncs the environment exactly to that
  member's packages and the root dev group (`uv sync --package`), removing
  the other members', so an undeclared sibling import fails even when many
  members share one job; it runs each member with one xdist worker per CPU of
  the job (`PYTEST_XDIST_AUTO_NUM_WORKERS`, capped at
  the cgroup CPU quota).
- **A pull request label picks the prek and pytest runner.**
  `ubuntu-26.04` by default; a `ci-runner:<label>` label naming one of the
  GitHub-hosted runners listed in `ci.yml` (`ubuntu-slim`, `ubuntu-latest`,
  the pinned Ubuntu versions and their `-arm` twins) runs both on that runner instead, from the
  next push. The `runs-on` expression yields only those literals, the first
  listed label wins, `ci-runner:no-slim` overrides `ci-runner:ubuntu-slim` and
  moves every other job of the run that defaults to `ubuntu-slim` off it
  (the packaged-tools check and the CodeQL Actions analysis, to
  `ubuntu-26.04`); `ci-ok` always runs on `ubuntu-26.04`; the first job, `changes` ("Determine build
  params"), runs on the picked runner too, and the downloads pinned by SHA-256 (Jujutsu, lychee)
  carry a digest per architecture.
  `--changed-file` reads the changed paths from a file or `-` for stdin, with
  path separators normalised (#1767); `--paths` feeds the local
  `workspace-pytest` hook, which runs the same members a pull request would,
  in parallel (`pytest -n auto`), except that its file filter leaves out
  `.github/workflows/ci.yml` and `.github/workflows/tests.yml`, so edits to
  these workflows do not run every member locally; CI still does (#1764).
  The hook passes the range prek exports for a `--from-ref` / `--to-ref` run
  (`PRE_COMMIT_FROM_REF` / `PRE_COMMIT_TO_REF`) as `--base-ref` / `--head-ref`,
  else `HEAD` as the base on commit, so a dev-version bump runs no member
  locally either.
  `reads` lists repository-relative POSIX paths or glob patterns, matched
  case-sensitively against changed names before the Markdown/manifest exclusions.
  It covers inputs outside the member and deleted files without reading the
  filesystem; `**` matches recursively.
  The local hook passes those paths through to the same selector (#2420).
  `tools/vetted-ops` declares no Markdown there, `tools/dev` only the
  pre-flight checker's, and `tools/security-management` only the few files it
  parses: their tests that scan the repository's docs carry the `repo_docs`
  marker, and the `vetted-ops-doc-tests`, `dev-doc-tests` and
  `security-management-doc-tests` hooks run only those on any `.md` change,
  locally and in CI's `prek (hooks)` job, so a docs edit does not run those
  whole suites.
  The `ruff`, `ruff-format` and `ty` workspace hooks match Python and
  `pyproject.toml` anywhere under `tools/`, `plugins/` and `ai-tutors/`,
  so a pull request changing Python in a
  plugin or a member-root script no longer skips them;
  `tools/dev/tests/test_workspace_hook_filters.py` runs every member path from
  `git ls-files` through each hook's pattern (#2207).
- **Members share their static-check settings; ty type-checks the workspace.**
  Every member's ruff config `extend`s `tools/dev/shared/ruff.toml` (line
  length, target, rule selection including the `ANN` rules that require
  every function to be annotated, and `ISC004`, which flags an implicit string
  concatenation inside a list, tuple or set as a possible missing comma, the
  check CodeQL would otherwise raise only after a push (#2725)) and keeps only
  its path-based settings,
  which ruff would resolve against the base's directory; tests are exempt
  from `ANN`.
  Every member and the root require Python 3.14 (`requires-python = ">=3.14"`
  in all 85 `pyproject.toml` files) and the workspace runs on it (root
  `.python-version`); ruff targets `py314` from the shared base, and ty checks
  each member against its own `requires-python` (#2476, #2478).
  The former `>=3.11` floor for code a bare `python3` ran is gone, because
  every start of framework Python now goes through the `magpie-python`
  launcher (`plugins/magpie-setup/launcher/magpie-python`), which runs an installed
  3.14 (#2477); the `check-no-bare-python` hook fails a bare interpreter
  (including one reading its program from stdin, `python3 -`), a package
  started by its `__init__.py` path, or a `uvx … python@…`; the few scripts
  that must run without the launcher are listed with a reason (#2541).
  ty replaces mypy, pinned exactly while it is pre-1.0.
  It runs on every member unless the member opts out with `skip = ["ty"]`
  (none does, #2474),
  with ty's default rules plus the unused-ignore, redundant-cast,
  possibly-unbound and `missing-override-decorator` rules (every overriding
  method carries `@typing.override`), warnings failing the run, and `# type: ignore` not
  honoured, so every suppression is an explicit `# ty: ignore[<rule>]` that
  the unused-ignore rule checks.
  Those shared settings live in `tools/dev/shared/ty.toml`, which
  `run-workspace-check.sh` passes as flags, since `ty check --config-file`
  would replace a member's own `[tool.ty]` (its path scope) instead of
  merging with it.
- **One CI workflow nests prek, the tests and CodeQL, behind one gate.**
  `ci.yml` owns the triggers and the concurrency group,
  and calls `pre-commit.yml`, `tests.yml` and `codeql.yml` as reusable
  workflows (which declare no concurrency of their own: there
  `github.workflow` is `ci.yml`'s name, so a group would cancel the caller).
  Their checks are named `<caller job> / <job>`.
  Its `changes` job picks the pytest jobs and the CodeQL analyses once, and hands them to the called workflows as inputs;
  its `ci-ok` job, the one check `.asf.yaml` requires of it, runs `if: ${{ !cancelled() }}` (after a failure, but not in a run a newer push cancelled) and passes only when `changes` and every called workflow ended `success`.
  A called workflow skips its matrix only on an exactly empty `[]` selection.
  That leaves `tests.yml` a success, since its packaged-tools job still runs, but `codeql.yml` has no other job and ends `skipped`,
  which `ci-ok` accepts only when the CodeQL selection is exactly `[]`.
- **`main` is checked by a scheduled canary, not per merge.**
  `ci.yml`, `rat.yml` and `zizmor.yml` run on `main` four times a day and when started by hand, not on each push to it;
  release branches still run on every push.
  `canary-report.yml` opens an issue, or comments on the one still open, when a scheduled run of them fails.
  The release branches `v*-test` and `v*-stable` require the same checks as `main`, and the `fast-forward-only` status, through rulesets of their own;
  both keep a linear history, and `v*-test` takes changes through a pull request (#3220),
  which a committer completes by fast-forwarding the branch to its head (`git-fast-forward-pr`, which holds the required checks itself).
  `fast-forward-only.yml` posts a `fast-forward-only` commit status on every open PR to a release branch:
  `pending`, with the reason, on a `backport-sync-*` PR and on any PR to `v*-stable`, and `success` on the others.
  It runs from the default branch on `labeler-signal.yml`'s completion and hourly, and takes only the head SHA from the event;
  `dispatch-pr-ci.yml` posts it on the PRs a workflow opens.
  `codeql.yml` keeps its own weekly schedule, which analyses both languages.
- **The static checks run as two parallel jobs.**
  `pre-commit.yml` runs the hooks in one job, and the workspace type check,
  lychee and the Claude Code mod and floor checks in the other; `ci-ok`
  passes only when both succeed.
  The jobs share one uv cache and one prek hook-env cache, and only the hooks
  job saves them, after building every hook's environment, so parallel jobs
  never race to save the same key.
  uv's cache in the prek, pytest and packaged-tools jobs is an ASF stash
  (`apache/infrastructure-actions/stash`, a workflow artifact), not an Actions
  cache, under a stable key per job and runner: restored before uv runs, and
  saved after `uv cache prune --ci` on `main` and on a pull request that found
  none, by one job per key.
  The pre-PR gate is `prek run --all-files --skip workspace-pytest` then
  `prek run workspace-pytest --from-ref origin/main --to-ref HEAD`
  (`AGENTS.md` § Local setup).
  `ci-ok` fails unless member discovery (in `changes`) succeeded, the matrix either succeeded or was skipped on an
  explicitly empty `[]` selection (#1807), and every copied plugin tool
  started once from a temporary copy outside the checkout (#2170).
  CodeQL, not a required check, picks its analyses per pull request: `python`
  only when a `.py` file changed, `actions` only when something under
  `.github/` did, both when the workflow itself changed or on the canary of
  `main` or the weekly schedule (#1718); the Python analysis runs on
  `ubuntu-26.04` with a 30-minute ceiling (#1719).
- **Every required check runs on stacked PRs.** The `zizmor` workflow's
  `pull_request` trigger carries no `branches:` filter, because that filter
  matches the PR's base branch and a stacked PR based on another PR's branch
  would wait forever on the required `zizmor` check; its `push` trigger stays
  limited to the release branches, and the canary covers `main` (#1440).
- **Labels are pre-applied on every push, and only ever added.**
  `labeler-signal.yml` is a `pull_request` run with no permissions, checkout
  or code (on opened, reopened, synchronize, ready_for_review, edited and
  closed); its completion fires `labeler.yml` on `workflow_run`, which always
  runs from the default branch and never uses `pull_request_target` or checks
  out anything from a PR.
  The only value it takes from the event is the head SHA, checked to be 40 hex
  characters and used to find the open non-bot PR (or, once merged, the merged
  one).
  A daily schedule labels any open non-bot PR still without a `family:*`
  label, and `workflow_dispatch` labels one PR or runs that safety net.
  Runs queue per head SHA, so a signal from one PR never replaces another PR's pending run.
  `cancel-merged-pr-runs.yml` cancels a merged PR's still-active runs on the push that merges it, with an hourly pass as a safety net;
  it never cancels push runs, the labeler's own runs,
  or runs on a commit that is also an open PR's head.
  A label a maintainer removes comes back only when the PR is pushed again and
  still matches the rule.
  The changed-files label limit is 20; a pull request over it gets
  `family:cross-family` from a step that checks out the default branch and
  runs `tools/dev/labeler-cliff.py`, instead of no label at all.
  Eval fixtures and spec-loop specs do not count as touching their tool; they
  are `family:dev`, with `.asf.yaml`, the root Node manifests and
  `.claude/settings.json`.
  The labels are a starting point to correct, not the answer (#1382, #1527).
- **Labels pass on to linked issues, gated by author trust.** The PR's
  `family:` / `capability:` / `contract:` / `substrate:` labels are added to
  the issues it closes.
  For an OWNER, MEMBER or COLLABORATOR author they are also added to issues
  its body introduces with a reference phrase ("Part of #N", "Refs #N",
  "Related to #N", "Relates to #N", "Follow-up to #N", as `#N` or this
  repository's issue URL); a passing `#N` is not a reference (#1528).
  Anyone else's body is never read: once merged, their PR labels only the
  issues whose timeline `ClosedEvent` names that PR as the closer.
  Each number is checked to be an issue, not a PR, and at most 20 are
  labelled per PR.
- **Eval trust roles stay separate.** Mock tool output in `report.md` enters the user turn as untrusted data.
  Repository policy read from a trusted revision may enter through a case-level `trusted-context.md`, which the runner appends only to the system prompt.

- **Token measurement provenance.** Counts cover the full UTF-8 file with
  LF-normalized line endings, frontmatter and comments included. They are
  calculated on demand with the pinned tokenizer, so independent skill PRs do
  not conflict on generated metadata. Legacy `measured_tokens:` lines are
  ignored during migration and rejected by the validator.
  Vocabulary preparation is explicit and checksum-verified; missing or
  corrupt caches block measurement before a network request.
  A `tiktoken` bump that changes tokenization changes the generated table and
  should be reviewed in the same PR.
  These file counts are distinct from estimated session costs and runtime
  percentiles.
- **Runtime evidence is scoped.** An opt-in replay benchmark captures actual
  CLI-reported input, cache, and output usage for synthetic full-entrypoint
  decision-to-draft/report tasks. It records prompts' source hashes, model/CLI
  versions, failures, and responses. Sample p50/p90 use documented interpolation;
  they are not population estimates for live workflows. CI never runs paid
  model benchmarks automatically. Before any paid call, case modes must match
  the selected skill frontmatter. Summaries group by both mode and skill;
  they must not pool different skills into a mode-wide percentile. Published
  metadata corrections preserve original usage, responses, and prompt hashes.
  Patch-drafting replays do not certify patch application or passing tests.

## Out of scope

- The maintainership modes themselves.
- The spec-loop tooling, which lives in `tools/spec-loop/` and is
  documented in [`../README.md`](../README.md), not here.

## Acceptance criteria

1. `skill-and-tool-validate` enforces required frontmatter + link integrity.
2. `list-skills` generates its index from live frontmatter, covering every
   install method (snapshot, framework checkout, marketplace plugin,
   Antigravity plugin, Pi package) and
   grouping by declared `family:`.
3. Each meta tool ships with its own tests.
4. Frontmatter values for `mode`, `status`, `capability`,
   `organization`, and `source` are validated against documented
   vocabularies; unknown organizations fail unless the organization
   exists under `organizations/`.
5. Capabilities declared in skill frontmatter and tool READMEs are
   present in `docs/labels-and-capabilities.md`; taxonomy entries with no
   implementation are explicitly marked reserved or future. The tool
   READMEs' `**Capability:**` lines also generate `.github/labeler.yml`
   (`tools/dev/generate-labeler-config.py`, kept in sync by a prek hook),
   together with skills' `family:` / `capability:` frontmatter; that config
   pre-applies the labels to PRs and their linked issues, and every taxonomy
   label has a labeler rule or an `UNMAPPED` reason (`check-labeler-coverage`).
6. `docs/modes.md` skill lists and shipped counts are checked against
   live skill frontmatter.
7. `spec-inventory` emits a compact, deterministic routing map for specs,
   skills, and tools, and has its own tests.
8. `skill-evals` keeps mock tool output in the user turn and appends optional
   trusted repository context only to the system prompt.
9. `skill-evals` never reports PASS for a case in which nothing was graded:
   a CLI that emits no JSON, or exits non-zero, errors unless the suite
   explicitly asserts on the wrapped output.
10. `skill-evals` reads no fixture whose resolved path leaves
    `tools/skill-evals/evals`, and re-asks a dropped grader verdict once
    without ever re-asking a verdict the grader gave.
11. The validator fails a skill whose `name:` does not match the
    directory holding its `SKILL.md`.
12. Every `SKILL.md` has its token count calculated deterministically on demand
    by `skill-token-count --check`.
13. `check-claude-mods` fails a plugin whose hooks module does not pass
    `claude plugin validate --strict` or whose `claude plugin test` run
    fails or finds no tests, and CI runs it whole-repo on every pull
    request and on the canary of `main` (#1564).
14. `vendor-neutrality-score` counts each `+`-joined `**Vendor:**` entry
    as a separate backend vendor, counts every adapter in a tool's
    `**Registry:**` JSON `adapters` object as a backend vendor, and
    rejects `agnostic` mixed with named vendors, an empty entry (#1575),
    a registry adapter entry that is not an object, adapter names
    that collide after trimming whitespace and ignoring case, and adapter
    names containing a control character or `|` (#3628).
15. A pull request's `tests` run picks only the workspace members its
    changes affect, and the required `ci-ok` gate fails when member
    discovery fails, the matrix fails or is skipped on anything but an exactly empty selection,
    or a packaged tool cannot start (#1717, #1807, #2170).
16. `pre-release-sweep` changes nothing before its PR plan is approved,
    lands one concern per PR, and closes no issue on a commit message
    alone or without the maintainer's confirmation; its classification of
    open issues, and Step 5's pointer to its publishing steps, are covered
    by `tools/skill-evals/evals/pre-release-sweep/`.
17. `check-claude-floor` fails when `claude plugin validate`, from the
    release that `min_version` names and without `--strict`, rejects the
    marketplace or any plugin it lists. CI runs it on the canary of `main`
    and on each pull request that changes a plugin, the marketplace or the
    floor (#2248).
18. The `skill-size` check and the pre-flight's `oversize` finding measure a
    skill named in `SKILL_BODY_EXCEPTIONS` against its own body cap, report
    growth past that cap with the cap shown, and never relax the always-on
    budget; `tools/setup-preflight/tests/test_oversize.py` keeps every entry a
    real skill with room above its current body (#2526).
19. `skill-evals` refuses an assertion key in `assertions.json` that does not
    start with `has_` or `mention_` (#2487).
20. `skill-evals` takes the results of checks the caller runs only from
    `caller-checks.json`, and for such a case fences the case input with a
    token the input cannot contain, so a run context planted in the case
    input stays data; a case without the file gets neither (#2556).
21. `skill-and-tool-validate` fails a `SKILL.md` whose body is over
    24,000 UTF-8 bytes, and `vendor-neutrality-score` classifies a skill
    from its `SKILL.md` body and sibling Markdown together.

## Validation

```bash
uv run --project tools/skill-and-tool-validator --group dev pytest
uv run --project tools/skill-and-tool-validator --group dev skill-and-tool-validate
uv run --project tools/skill-evals --group dev pytest tools/skill-evals/tests
uv run --project tools/spec-inventory --group dev pytest tools/spec-inventory/tests
uv run --project tools/dev pytest tools/dev/tests/test_ci_pytest_batches.py tools/dev/tests/test_ci_gate.py tools/dev/tests/test_ci_runner.py tools/dev/tests/test_workspace_pytest_refs.py tools/dev/tests/test_check_claude_floor.py
```

## Known gaps

- **Frontmatter validation is still shallow.** Current validation covers
  required fields, but the next pass should make `mode`, `status`,
  `capability`, `organization`, and `source` combinations explicit and
  test-backed.
  Unverified at this sync: `validate_frontmatter` checks `mode`, `capability`
  and `organization` one key at a time; whether any combination check is still
  needed was not re-assessed.
  <!-- gap-closes-when: none (narrative) -->
- **No adopter pilot has submitted a validated report.** The shape is defined
  in `docs/pilot-report-template.md` and enforced by
  `tools/pilot-report-validator/`, but the template is the only file in the
  tree carrying that frontmatter.
  <!-- gap-closes-when: none (narrative) -->
- **The 500-line cap is advisory.** `skill-line-limit` is a SOFT check, so
  nothing blocks a `SKILL.md` growing past it. These are over it,
  per `skill-and-tool-validate`'s `skill-line-limit` warnings:
  `issue-triage` (540), `issue-stale-sweep` (537),
  `issue-reassess` (528), `issue-reproducer` (520) and
  `audit-finding-fix` (512); `release-verify-rc` dropped under it when it was
  split (#2441), and `issue-deduplicate` when it was split for the
  skill-body load cap.
  <!-- gap-closes-when: none (narrative) -->
