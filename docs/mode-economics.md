<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Mode economics — what does each mode cost to run?](#mode-economics--what-does-each-mode-cost-to-run)
  - [How to read this page](#how-to-read-this-page)
    - [What "tokens" means here](#what-tokens-means-here)
    - [Always-on skill tokens](#always-on-skill-tokens)
    - [Measured skill-file tokens](#measured-skill-file-tokens)
    - [Measured runtime replay sample](#measured-runtime-replay-sample)
    - [Model classes](#model-classes)
  - [Per-mode token shape](#per-mode-token-shape)
    - [Triage](#triage)
    - [Mentoring](#mentoring)
    - [Drafting](#drafting)
    - [Pairing](#pairing)
    - [Meta](#meta)
    - [Modes not yet covered](#modes-not-yet-covered)
  - [Model class and mode cost shape](#model-class-and-mode-cost-shape)
  - [Local and self-hosted inference](#local-and-self-hosted-inference)
  - [Reducing costs](#reducing-costs)
  - [Long-term: the ASF inference endpoint](#long-term-the-asf-inference-endpoint)
    - [Planned: measuring the modes against LLMAO](#planned-measuring-the-modes-against-llmao)
    - [ASF-only: initial LLMAO Tier 1 observations (2026-12-26)](#asf-only-initial-llmao-tier-1-observations-2026-12-26)
  - [Cross-references](#cross-references)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Mode economics — what does each mode cost to run?

> **Indicative, not a quote.** The numbers on this page describe the
> measured file sizes, bounded replay samples, and unvalidated planning estimates.
> Token prices vary by provider, model, date, and discount tier. Always
> multiply by your own provider's current rate — or by zero if you are
> running local inference.

This page exists because [MISSION.md § Affordability](../MISSION.md#affordability-and-vendor-neutrality--the-public-good-commitment)
commits to documenting mode economics honestly: a maintainer evaluating
adoption should be able to make an informed decision, not discover the
cost after the fact. The same data informs the long-term capacity
planning for an ASF-hosted inference endpoint
(see [Long-term: the ASF inference endpoint](#long-term-the-asf-inference-endpoint)).

---

## How to read this page

### What "tokens" means here

One token ≈ 0.75 words in English prose, or roughly one character in
structured code or JSON. Token counts on this page use **K** for a
thousand tokens and **M** for a million (so `30K` = 30,000 and
`1.5M` = 1,500,000). Practical anchors:

| Content | Approximate token count |
|---|---|
| Typical bug-report body (400 words) | ~530 tokens |
| Small PR diff (50 lines changed) | ~800 tokens |
| Medium PR diff (300 lines changed) | ~5K tokens |
| Large PR diff (1,500 lines changed) | ~25K tokens |
| Mail thread, 10 messages | ~3K–8K tokens |

Full skill-file sizes are measured separately in the generated table below.
They describe the file loaded when that skill is invoked, not the full session
or the [always-on](#always-on-skill-tokens) skill-listing cost. Referenced documents and tool output
add further context. Other token ranges on this page are planning estimates;
they are not measured runtime percentiles. The separately labeled replay
benchmark below provides sample percentiles for its own bounded workloads.
Different model tokenizers can produce different counts; no universal conversion
percentage is assumed.

### Always-on skill tokens

This is the one definition of a skill's always-on cost; every other figure and budget in the repository points here.

A skill's **always-on cost** is its frontmatter `name` + `description` + `when_to_use`, at ~4 characters per token.
That text sits in the model's context in every session, for every installed skill at once, whether or not the skill is ever invoked.
The `SKILL.md` body is not part of it: it loads only when the skill runs, and is measured in the next section.

`when_to_use` counts because Claude Code builds its session-start skill listing as `name: description - when_to_use`,
and truncates the combined `description` + `when_to_use` past 1,536 characters (the [validator](../tools/skill-and-tool-validator/README.md) enforces that cap).
A harness that reads only the Agent Skills fields `name` and `description` pays less, so the figure is an upper bound across the supported harnesses.

[`tools/dev/estimate-skill-tokens.py`](../tools/dev/estimate-skill-tokens.py) implements the definition.
It prints the per-family totals that [`docs/setup/marketplace.md`](setup/marketplace.md#choosing-a-plugin-which-families) and [`docs/quick-start.md`](quick-start.md) publish (`--check` fails the build when they drift),
and `--per-skill` prints the per-skill figure that the [`optimize-skill`](../plugins/magpie-utilities/skills/optimize-skill/SKILL.md) and [`write-skill`](../plugins/magpie-utilities/skills/write-skill/SKILL.md) budget is set against.

### Measured skill-file tokens

Calculate with `uv run --project tools/skill-token-count skill-token-count --table`.
The [measurement tool](../tools/skill-token-count/README.md) documents the scope
and normalization. Where the per-skill figures live and how to print them is at
the end of this section.

Every non-`setup` skill's figure below includes the shared reconciliation
pre-flight check, and is **smaller than it was before that check existed**.

The check first grew the shared pre-flight block from 1,679 to 3,271
tokens — **+1,608** on each of the 65 skills carrying it, +49.0% on the
smallest. Three changes reversed that, each removing a layer rather than
adding one. The block was split into a decision path and a cold sidecar.
Then the deterministic half — read a lock, order two versions, compare
two hashes, subtract two dates, decide whether a proposal was already
shown — moved out of prose entirely into
[`tools/setup-preflight`](../tools/setup-preflight/README.md), which the
block runs as one command. Then the rules prose moved there too, and the
command now emits the sections its own findings name, so there is no
second file to read and no per-skill copy of one.

The block is **635 tokens** (585 before the Subversion personal layer
joined its path), against 1,679 before the check existed and
3,271 at its peak. Each of the 65 skills is **1,075–1,081 tokens cheaper
than on `main`** while carrying the whole check: `ci-runner-audit` 3,281 →
2,203 (−32.9%), and the sidecar that briefly cost 2,516 tokens × 65 copies
in the repository is gone.

The rules are 2,057 tokens across eight sections, held once in the tool. A
run that needs one pays for one — typically 120 to 580 tokens — and the
ordinary `{"verdict": "ok"}` pays for none.

The first-run welcome guides ride the same verdict:
a `welcome` finding carrying one guide and the `welcome` rules, roughly 1,300 tokens.
At most one guide per run, each paid on at most three runs per user (fewer once dismissed) —
the general guide on any skill, a family's on that family's skills —
and again only on the first run after an upgrade lifts a dismissal.
`--no-welcome` leaves it out.

What is left in the block is the part a model is for: run the command,
stay silent on `ok`, follow the rules a finding carries, and never run
`/magpie-setup:setup adopt` unattended. What is left in neither is the
arithmetic, which is now tested rather than graded.

Each skill's count is calculated on demand with
[`tools/skill-token-count`](../tools/skill-token-count/README.md) (pinned
`tiktoken`, `cl100k_base`): the full UTF-8 file, frontmatter and comments
included. The [website](https://magpie.apache.org/docs/mode-economics/)
renders the per-skill table at build time; to print it locally:

```bash
uv run --project tools/skill-token-count skill-token-count --table
```

The table is not committed here. Keeping counts out of skill frontmatter means
independent skill PRs do not conflict on generated metadata.

<!-- SKILL TOKEN TABLE — the website build replaces this marker with the output of `skill-token-count --table`. -->

### Measured runtime replay sample

On 2026-09-11, 30 actual Claude Code invocations ran synthetic tasks through
five skills across four modes to their final draft/report boundary: three scenarios per skill,
two repetitions each, using `claude-haiku-4-5-20251001` and Claude Code 2.1.268.
Full entrypoints and sibling Markdown references were supplied, along with
captured configuration and tool observations. Live tools and posting were disabled.

| Mode and measured skill | Runs | p50 total tokens | p90 total tokens |
|---|---:|---:|---:|
| Triage: `issue-triage` | 6 | 34,825 | 35,055 |
| Mentoring: `pr-management-thread-mentor` | 6 | 28,907 | 29,592.5 |
| Mentoring: `good-first-issue-author` | 6 | 26,567 | 26,653 |
| Drafting: `issue-fix-workflow` | 6 | 28,714 | 29,406.5 |
| Pairing: `pairing-self-review` | 6 | 22,975 | 24,475 |

Totals use CLI-reported per-model usage, including uncached input, cache creation,
cache reads, output, and auxiliary CLI calls. Thinking is included in output,
not added twice. These are token-traffic counts, not equivalent billing units.
p50/p90 use inclusive linear interpolation. Six runs across three synthetic
scenarios are an exploratory sample, not typical costs for an entire mode.

Concrete first-attempt examples:

- **Triage:** classify an empty-input bug and draft a proposal: **34,962 tokens**.
- **Mentoring:** draft regression-test guidance for a newcomer: **29,207 tokens**.
- **Mentoring, issue authoring:** draft an issue for a missing test: **26,131 tokens**.
- **Drafting:** draft a one-file empty-input fix and regression test: **28,600 tokens**.
- **Pairing:** review one file whose empty-input guard was removed: **22,406 tokens**.

The [measurement report](../tools/skill-token-count/benchmarks/2026-09-11.md)
provides input/cache/output breakdowns and methodology. The
[records and final responses](../tools/skill-token-count/benchmarks/2026-09-11.json)
and [synthetic corpus](../tools/skill-token-count/benchmarks/replay-v1.json)
provide the first 24 calls. The [Drafting report](../tools/skill-token-count/benchmarks/2026-09-11-drafting.md),
[records](../tools/skill-token-count/benchmarks/2026-09-11-drafting.json), and
[corpus](../tools/skill-token-count/benchmarks/drafting-v1.json) cover six further
calls on an empty-input fix, a weighted-mean denominator fix, and a two-module
summary fix. All 30 CLI calls produced artifacts; completion is not a correctness
grade. One two-file review miscounted deleted lines. One Drafting response
asserted that tests were green inside its proposed PR text although no tests ran.
These outputs need human review and are not verified fixes.

The initial sample mislabeled `good-first-issue-author` as Drafting. It is
Mentoring; metadata has been corrected without changing prompts, usage, or
responses. Legacy `drafting-*` case IDs in that sample refer to issue authoring.
The collector now checks each case against the skill's declared mode before
launching calls. Percentiles are grouped by skill, not pooled across a mode.

These observations do not measure live GitHub/tool calls, follow-up discussions,
patch application and test execution, or multi-agent pipelines. They must not be substituted
for the broader planning ranges below or generalized to other models.

Security draft pre-flight also loads the shared CC-resolution rule from
`tools/mail-source/contract.md`: approximately 600 additional tokens once
per run, estimated from the rule's prose and configuration identifiers.
It reuses already-loaded project/organization configuration and adds no
mail or tracker calls, so the per-mode ranges below remain unchanged.

### Model classes

Skills are written against a capability contract, not a vendor.
Three capability classes cover the realistic range for these workflows:

| Class | Parameter scale | Characteristics |
|---|---|---|
| **Small** | ~7B–13B equivalent | Fast and cheap. Good at extraction, classification, and short structured drafts. Struggles on long-chain reasoning, large contexts, and novel patterns. |
| **Mid-tier** | ~70B equivalent | Balanced quality and cost. Handles the full skill catalogue well. Recommended starting point for new adopters. |
| **Large** | Frontier reasoning | Highest capability and highest cost. Use where mid-tier recall or reasoning falls short — complex security analysis, multi-step code fix drafting, detecting novel vulnerability patterns. |

Local models (Ollama, vLLM, llama.cpp) map onto Small or Mid-tier by
capability; they incur hardware cost rather than per-token billing. See
[Local and self-hosted inference](#local-and-self-hosted-inference).

---

## Per-mode token shape

**Planning estimates are unvalidated hypotheses, not observed bounds or averages.**
The replay p50 column refers only to the exact skill and synthetic workload
above, using Claude Code's total token traffic including cache and auxiliary
calls. `Not measured` means there is no corresponding session evidence here.
It does not mean zero, and another skill's p50 must not be substituted.

For example, `issue-triage` has replay p50 **34,825**, above the old **4K-15K**
planning estimate; `pr-management-thread-mentor` also exceeds its estimate. Loading
full entrypoints and sibling references plus CLI overhead differs from the
unspecified protocol behind those estimates. We cannot attribute the discrepancy
to one cause or validate the old bounds from this sample. Use a workload-matched
pilot for budgeting; the old estimates are retained for context, not as a cap.

### Triage

Most Agentic Triage skills are read-bounded: the
expensive part is loading context (PR diff, report body, existing
issue sample), not generating output. Every output is a short
proposal — a label suggestion, a routing recommendation, a
classification with rationale — so output tokens are low relative
to input.

| Skill | Typical invocation | Planning estimate | Primary cost driver | Replay p50 tokens |
|---|---|---|---|---|
| `pr-management-triage` | Single PR triage pass | 10K–20K | Number of classifications and actions present (each loads its own file); the sweep data itself stays in files `tools/pr-management` reads | Not measured |
| `pr-management-stats` | Weekly queue report | 10K–50K | Number of open PRs read | Not measured |
| `pr-management-code-review` | Single PR deep review | 15K–80K | Diff size; code-heavy PRs are expensive | Not measured |
| `pr-management-stack-review` | One stack (5–10 layers) | 30K–150K | Lines read in full (Tier A/B); structure is script-side and nearly free, mechanical and generated layers cost one exemplar each | Not measured |
| `issue-triage` | Single issue classification | 4K–15K | Issue body length + similar-issue cross-check sample | 34,825 |
| `issue-reassess` | Pool-level sweep (10 issues) | 30K–120K | Pool size; batch cost scales linearly | Not measured |
| `issue-board-sync` | One pass over the configured boards | 5K–15K | Estimated; the rules run as code, so the cost is the printed plan; skill experimental | Not measured |
| `security-issue-import` | Single inbound report | 8K–25K | Report length + known-dup cross-check | Not measured |
| `security-issue-import-from-pr` | Single security PR import | 10K–30K | PR diff + associated discussion | Not measured |
| `security-issue-import-from-md` | Batch import (5 findings) | 15K–60K | Number of findings × finding length | Not measured |
| `security-issue-deduplicate` | Two-tracker merge | 10K–30K | Tracker age and mail-thread depth | Not measured |
| `security-issue-invalidate` | Single invalid close | 8K–20K | Report length + reply draft | Not measured |
| `security-issue-sync` | Full tracker reconciliation | 20K–100K | Tracker age, mail-thread depth, linked PRs | Not measured |
| `security-cve-allocate` | CVE allocation workflow | 5K–12K | Mostly procedural; low variance | Not measured |
| `security-model-verify` | One repository, both checks | 10K–40K | Reads the chain plus the whole model document; a shared model is read once for the repository set | Not measured |
| `contributor-identity-map` | One contributor's channel identities | 5K–20K | Number of reachable sources and name-match candidates | Not measured |
| `contributor-activity-sweep` | Single-contributor activity card | 10K–40K | Activity volume in the configured window | Not measured |
| `contributor-sentiment` | Full sentiment gate report | 20K–80K | Number of threads and signals sampled | Not measured |
| `contributor-nomination` | Nomination evidence brief, per candidate | 20K–70K | Contributor activity breadth read, plus the conversations on up to 50 authored items, 50 comment threads and 20 reviews for the automated-contribution discount, and any project expectation documents; several candidates multiply it, and the `[DISCUSS]` email step adds `discuss.md` (~2K) once per run | Not measured |
| `repo-hardening-audit` | One repository: the default branch and each confirmed live release branch | 25K–90K | Estimated. The step pages that run (cloud, release branches, under `asf` the allowlist report) and the printed summary; the saved reads and each branch's workflow files stay in files the tools read. Each live candidate shown and each allowlist comment drafted adds a little | Not measured |

**Illustrative planning assumption, not a measured average:** assuming 10K-30K
tokens per item and 50 items per week gives 500K-1.5M tokens/week. The measured
replay above exceeds that per-item assumption; validate it for your workload.

The optional `workflow-security-audit --hardening-json` scan maps diagnostics to catalogue IDs locally.
The agent reads the findings and any errors without loading the catalogue or raw workflow fragments.

PR triage's session recovery adds the [recording and recovery protocol](../plugins/magpie-pr-management/skills/pr-triage/recovery.md) to the context loaded when applying actions.
Every actual mutation now also needs an intent checkpoint, a fresh result read and a result checkpoint; no-op fields need no mutation receipt.
History and recovery are loaded on demand, and undo planning remains deterministic Python.
These extra reads and receipts scale with operations, not just PR count; the broad estimates above have not been re-benchmarked for this path and must not be read as measured recovery costs.

### Mentoring

Agentic Mentoring is conversational and per-reply: the agent reads thread
context, project conventions, and contributor history, then produces
a single targeted response. Cost per reply is moderate; total weekly
cost depends on contributor volume.

| Skill | Typical invocation | Planning estimate | Notes | Replay p50 tokens |
|---|---|---|---|---|
| `pr-management-thread-mentor` | Single threaded reply | 6K–20K | Estimated; skill experimental | 28,907 |
| `good-first-issue-author` | One candidate → one issue draft | 6K–18K | Estimated; reads one candidate + named source files, no full-thread history; skill experimental | 26,567 |
| `newcomer-issue-explainer` | One issue → one beginner explanation draft | 4K–12K | Estimated; reads one issue body + a small set of named source files; read-only; skill experimental | Not measured |
| `newcomer-pr-discovery` | One area/level query → one ranked PR reading list | 6K–18K | Estimated; bounded `gh pr list` / `gh pr view` reads; read-only; skill experimental | Not measured |
| `mentoring-welcome` | One first-time contributor → one welcome draft | 4K–12K | Estimated. Reads the opening post, the author's earliest issue or PR for `NONE`, and all conversation comments for eligible authors. Skill experimental. | Not measured |
| `onboarding-concierge` | One newcomer question → one grounded answer draft | 4K–12K | Estimated; reads `CONTRIBUTING.md` + the relevant doc excerpt; read-only; skill experimental | Not measured |
| `contributor-to-committer` | Single contributor activity brief | 20K–70K | Estimated; reads the contributor's activity history against the adopter's thresholds, plus the conversations on up to 50 authored items, 50 comment threads and 20 reviews for the automated-contribution discount, and any project expectation documents; read-only; skill experimental | Not measured |
| `contributor-calibrate` | One calibration run (~100 past nominations) | 150K–500K | Estimated; reads the private list's nomination threads (rows only are kept), then runs `contributor-metrics` per nominee and window with up to 10 pushback confirmations each; read-only until the confirmed config diff; skill experimental | Not measured |
| `contributor-candidate-screen` | One screening run (pool of ~100, ~15 listed) | 200K–800K | Estimated; count-only pre-filter over the pool, then `contributor-metrics` and community signals per survivor and listed candidate, plus two or three paragraphs each; writes only after confirmation; skill experimental | Not measured |
| `good-first-issue-sweep` | Backlog sweep (10 issues) | 20K–80K | Estimated; scales linearly with the number of issues scored; skill experimental | Not measured |

**Unvalidated planning assumption for Agentic Mentoring:** budget 10K–20K tokens per
contributor interaction. A project with 20 active contributors each
receiving 3 agent replies per week: roughly 600K–1.2M
tokens/week.

### Drafting

The most variable mode. Short reporter replies are inexpensive;
agent-drafted code fixes are expensive because the agent reads relevant
source files in addition to the issue or report.

| Skill | Typical invocation | Planning estimate | Notes | Replay p50 tokens |
|---|---|---|---|---|
| `security-issue-fix` — reporter reply | Single reply draft | 10K–35K | Reads report + canned responses + prior thread | Not measured |
| `security-issue-fix` — code fix | Agent-drafted fix + PR | 30K–150K | Adds source files; wide variance | Not measured |
| `issue-fix-workflow` | Issue fix + PR | 25K–120K | Bounded by what the skill reads from the codebase | 28,714 (patch draft only) |
| `release-backport-sync` | One milestone sync into a release test branch (about 10 picks) | 30K–120K | Estimated. Reads the milestone's PR list and the branch log (kept in files; the `candidates` helper does the matching), then one vetted call per pick, the checks, the PR body and the fast-forward. Scales with the number of picks and with conflicts redone by hand. Not yet measured. | Not measured |
| `security-model-update` | One update cycle | 40K–200K | Dominated by the corpus: closed trackers with discussion, the reporter threads, and the model itself. Scales with the window, not the diff | Not measured |
| `security-model-prepare` | First model for one project | 150K–600K+ | The deep surface pass over in-scope entry points is the cost, and it is meant to be — a model written from the README alone is a summary of marketing copy. Budget it as a project, not an invocation | Not measured |
| `repo-hardening-apply` | File recipes for one audit summary, one pull request per branch | 20K–80K | Estimated. Each diff is shown in full: once for the default branch, and once per release branch whose pins change, so the cost scales with the branches and workflows changed; the settings, cloud and publish steps add their own drafts | Not measured |

**Unvalidated planning assumptions for Agentic Drafting:** 15K-25K tokens
for reporter replies and 50K-100K tokens for code-producing invocations
depending on codebase scope. Limiting the skill to the relevant source
files is the single biggest lever on Agentic Drafting cost.

`security-model-prepare` is the outlier in this table and is best
budgeted separately: it is a one-off per project, its cost is
front-loaded into a code-reading pass whose whole purpose is to be
thorough, and what it produces is amortised across every later triage
decision the model routes. The recurring cost is
`security-model-update`, which is bounded by the window it is given.

### Pairing

Agentic Pairing runs in the developer's own development cycle, not on project
infrastructure — cost is per-developer-session. Multi-agent pipelines
multiply the per-pass cost by the number of review agents.
Whether a project reimburses contributors is a project policy decision.
The following ranges are estimates, not measured session costs.

| Skill | Typical invocation | Planning estimate | Notes | Replay p50 tokens |
|---|---|---|---|---|
| `pairing-self-review` | Pre-flight review of a local diff | 10K–60K | Estimated; skill experimental. Scales with diff size plus conventions, dependency, and release-policy doc length. | 22,975 |
| `pairing-multi-agent-review` | Full three-pass review | 30K–200K | Estimated; skill experimental. 3–4 × single-pass cost. Parallelism reduces latency, not billing. | Not measured |
| `pre-first-pr-check` | Newcomer pre-flight checklist on a local branch | 5K–20K | Estimated; skill experimental. Read-only; scales with diff size and convention docs read. | Not measured |

**Unvalidated planning assumptions for Agentic Pairing:** 15K-35K tokens
for a medium-PR self-review and 45K-90K for a three-agent review. The replay
measures only small self-reviews; the pipeline remains unmeasured.

### Meta

The **Meta** mode is mostly framework machinery — setup, utilities,
dashboards — whose cost is per machine or per repo rather than per
maintainership item, so it is not budgeted per invocation here (see
[`docs/modes.md` § Meta](modes.md#meta)). The exceptions with a
recurring per-item shape are `committer-onboarding`, which runs once
per new committer or PMC member, and `setup-upgrade`, which runs once
per machine and project after each Magpie version change:

| Skill | Typical invocation | Planning estimate | Primary cost driver | Replay p50 tokens |
|---|---|---|---|---|
| `committer-onboarding` | One post-vote onboarding walkthrough | 10K–30K | Mostly procedural; podling vs TLP path length | Not measured |
| `setup-upgrade` | One post-upgrade check, plan and approved apply | 20K–50K | Skill body is 7,224 tokens. Gather reads only the catalogue sections `setup_preflight.upgrade gather` calls for: about 9K tokens on a marketplace or self-adopted install, 19K on a snapshot, plus 23K when the isolated setup changed or is due a check (all whole catalogues, about 58K, before). The rest is one Bash call per applied item. Estimated. | Not measured |

`setup-detect-harness` returns `harness` and `source`, adding `candidates` only for ambiguous results.
Callers can run its local helper directly to avoid loading the skill.

---

<a id="auto-merge"></a>
<a id="agentic-autonomous"></a>

### Modes not yet covered

[Agentic Autonomous](modes.md#agentic-autonomous), formerly Auto-merge: off, not implemented; no measured token cost.

## Model class and mode cost shape

The table below describes the quality/cost trade-off per mode, not a
hard recommendation. "Viable" means acceptable recall on typical cases;
"Recommended" means the sweet spot between quality and cost; "Large
class" means quality requirements that mid-tier models often miss.

| Mode | Small class | Mid-tier class | Large class |
|---|---|---|---|
| Agentic Triage — classification / routing | Viable for most cases | Recommended default | Rarely needed |
| Agentic Triage — security import (novel patterns) | Miss rate is higher | Recommended default | For subtle or novel reports |
| Agentic Mentoring | Acceptable on simple threads | Recommended default | Not typical |
| Agentic Drafting — reporter reply | Acceptable | Recommended default | Rarely needed |
| Agentic Drafting — code fix | Often insufficient | Recommended default | Complex bugs or large refactors |
| Agentic Pairing — self-review | Limited recall on conventions | Recommended default | Anchor pass in multi-agent pipelines |

**Price comparison:** this page does not maintain a dated comparison of named
models, so it does not claim a current price multiplier between classes.
For a concrete budget, apply the selected provider's current input, output,
and cached-input rates to the corresponding measured token quantities.
The class labels alone do not establish an invocation's price.

---

## Local and self-hosted inference

Running a model locally (Ollama, vLLM, llama.cpp) shifts cost from
per-token billing to hardware:

| Inference path | Per-token cost | Typical hardware cost | Notes |
|---|---|---|---|
| Consumer GPU, Small-class quantised model | $0 | ~$0.10–0.50/hr (capex amortised over ~3 yr lifespan × moderate utilisation) | Viable for Agentic Triage and short Agentic Mentoring/Agentic Drafting |
| Cloud spot GPU, Mid-tier model | $0 | ~$1–4/hr depending on GPU class | Viable for all modes; latency is higher than hosted APIs |
| CPU-only, quantised Small model | $0 | Near-zero | Very slow; not recommended for interactive Agentic Pairing |

Local inference is also the simplest privacy answer for most skills:
data never leaves the machine, and no third-party data-processing
agreement is needed. The framework's vendor neutrality means local
paths use identical skill code to hosted paths.

---

## Reducing costs

1. **Match model class to task.** Agentic Triage classification and short
   Agentic Mentoring replies do not need a frontier model. Reserve Large-class
   for novel-pattern security analysis and complex multi-file code fixes.

2. **Scope code reads.** The biggest driver of Agentic Drafting cost is how
   many source files the agent loads. Small, well-named files help the
   skill read only what is relevant.

3. **Cache skill context.** Most agent CLIs support prompt-level
   caching. The skill file (size varies by skill class; see
   [What "tokens" means here](#what-tokens-means-here)) and stable
   project configuration files are ideal cache candidates — the first
   invocation pays; subsequent invocations are cheap on the cached
   portion. Note: most provider caches have a short TTL (Anthropic
   prompt cache: 5 min default, 1 h extended at higher write cost),
   so bursty same-session workloads benefit most; periodic triage runs
   spaced hours apart will typically miss the cache.

4. **Batch triage.** `issue-reassess` and `pr-management-stats`
   amortise context load across a pool. Running them weekly rather than
   per-event reduces overall token volume compared with individual calls.

5. **Run locally for development.** When authoring or testing a new
   skill override, use a local model. Save the hosted model for
   production invocations.

---

## Long-term: the ASF inference endpoint

[MISSION.md § Affordability](../MISSION.md#affordability-and-vendor-neutrality--the-public-good-commitment)
names an ASF-hosted inference endpoint as a long-term roadmap item: a
community-affordable, foundation-governed, audit-logged inference layer any
open-source maintainer — ASF or otherwise — can use without paying a vendor or
accepting a vendor's gift.

Part of that now exists. **LLMAO** (`llm.apache.org`) went live in September
2026 as the Foundation's sanctioned-inference gateway: a committer
authenticates with a personal access token, and it serves three self-hosted
models. The gateway's defaults, model list and known limitations are recorded
in [`organizations/ASF/organization.md`](../organizations/ASF/organization.md#inference-endpoint).

| Model | Context | Reasoning on by default |
|---|---:|---|
| `gemma4-26b` (recommended) | 131,072 | No |
| `qwen3.8-27b` | 131,072 | Yes |
| `qwen3-8b` | 40,960 | Yes |

One caveat matters for this page specifically:

- **It is a pilot, and its privacy class is `project-internal`.** LLMAO serves
  from rented third-party GPU hardware rather than ASF-operated infra, and
  pilot traffic must be treated as visible to gateway admins. It is carved out
  of the `*.apache.org` default approval, so it is **not** approved for
  `<private-list>` or `<security-list>` content. See
  [`tools/privacy-llm/models.md`](../tools/privacy-llm/models.md).

### Planned: measuring the modes against LLMAO

Only the initial ASF-only observations below appear on this page; do not infer
broader skill costs from the throughput numbers the gateway publishes — those
come from synthetic load, not from skill workloads.

The intended run reuses the harness that produced the replay sample above, so
the results are comparable rather than a separate methodology: the same corpus
and scenarios, `--model` pointed at each of the three gateway models, with
`ANTHROPIC_BASE_URL` and a committer PAT in the environment. What it would add
to this page is the thing the model-class table currently asserts from
capability reasoning rather than measurement — whether a ~26B self-hosted model
actually carries the mid-tier workloads, and which modes degrade first when it
does not.

Plain conversation and tool use against the gateway were verified in a Claude
Code smoke test with a committer PAT on 2026-12-14
([issue 1260](https://github.com/apache/magpie/issues/1260)), so the measurement
run can proceed; it is tracked in
[issue 1261](https://github.com/apache/magpie/issues/1261).

The file counts and bounded replays on this page are initial evidence for
the capacity planning and cost models a foundation-governed endpoint will need.
The planning estimates are not validated capacity requirements. As pilot
adopters accumulate real usage data, this page will be updated with observed
ranges rather than theoretical estimates, so the endpoint sizing argument rests
on evidence.

### ASF-only: initial LLMAO Tier 1 observations (2026-12-26)

> **ASF committers only.** Access to `llm.apache.org` requires an ASF committer
> PAT. These figures do **not** apply to non-ASF readers and are intentionally
> kept out of the main vendor-comparable tables above.

Sequential `claude -p --output-format json` runs on `apache/magpie` (one model
at a time, `2026-12-26`, pilot gateway under active capacity work; model
versions as served by `llm.apache.org` on that date):

| Task | Model | Effort | Wall-clock | Turns | Input tokens | Output tokens | Status |
|---|---|---|---:|---:|---:|---:|---|
| `tools/release-verify/README.md` summary | `gemma4-26b` | default | `34.3s` | 2 | `60,231` | `914` | OK |
| `tools/release-verify/README.md` summary | `qwen3.8-27b` | default (`high`) | `5.8s` | 1 | `0` | `0` | `400 BadRequestError` |
| `tools/release-verify/README.md` summary | `qwen3.8-27b` | `--effort medium` | `33.5s` | 2 | `61,337` | `1,056` | OK |
| `tools/release-verify/README.md` summary | `qwen3-8b` | default | `14.5s` | 2 | `59,709` | `162` | OK |
| `setup-status` (`SKILL.md` read) | `gemma4-26b` | default | `13.4s` | 2 | `58,684` | `570` | OK |
| `setup-status` (`SKILL.md` read) | `qwen3.8-27b` | `--effort medium` | `36.0s` | 3 | `102,291` | `1,012` | OK |
| `setup-status` (`SKILL.md` read) | `qwen3-8b` | default | `13.1s` | 1 | `27,106` | `114` | Skipped `Read` |
| `issue-triage` (`SKILL.md` read) | `gemma4-26b` | default | `11.1s` | 2 | `63,430` | `355` | OK |
| `issue-triage` (`SKILL.md` read) | `qwen3.8-27b` | `--effort medium` | `43.9s` | 2 | `63,461` | `1,537` | OK |
| `issue-triage` (`SKILL.md` read) | `qwen3-8b` | default | `12.2s` | 1 | `27,112` | `277` | Skipped `Read` |
| `apache/airflow#79920` (`issue-triage`, read-only) | `gemma4-26b` | default | `25.4s` | 3 | `101,329` | `1,529` | OK (`BUG`) |
| `apache/airflow#79920` (`issue-triage`, read-only) | `qwen3.8-27b` | `--effort medium` | `34.2s` | 3 | `65,003` | `1,150` | OK (`BUG`) |
| `apache/airflow#79920` (`issue-triage`, read-only) | `qwen3-8b` | default | `18.3s` | 3 | `62,397` | `111` | `400 ContextWindowExceededError` |

Observed failure modes and notes from these runs:

- `qwen3.8-27b` rejected Claude Code's default reasoning effort (`high`) with
  `400 litellm.BadRequestError: Hosted_vllmException - Unexpected reasoning effort high. Supported types are xhigh (default), medium, and low.`
  Passing `--effort medium` succeeded.
- `qwen3-8b` skipped the `Read` tool on both `setup-status` and `issue-triage`
  (1 turn) and returned generic lists instead of reading `SKILL.md`.
- On `apache/airflow#79920`, `qwen3-8b` hit its `40,960`-token ceiling on
  turn 3 (`400 litellm.ContextWindowExceededError`: `32,769` input + `8,192`
  requested output = `40,961 > 40,960`).
- `cache_read_input_tokens` and `cache_creation_input_tokens` were `0` across
  every run, so each turn resent the full input context.
- Every run emitted `[claude-code:unrecognized_model]` and the auto-mode
  classifier billing incompatibility notice for `llm.apache.org`.

Broader Tier 2 workloads (additional public issues and security-family skills,
plus sharing findings back with ASF Tooling) are tracked in
[issue 1261](https://github.com/apache/magpie/issues/1261).

---

## Cross-references

- [`MISSION.md` § Affordability](../MISSION.md#affordability-and-vendor-neutrality--the-public-good-commitment) — the policy commitment behind this page.
- [`docs/modes.md`](modes.md) — per-mode skill catalogue and maturity status.
- [`docs/prerequisites.md`](quick-start/prerequisites.md) — what you need to run the framework, including model-backend setup.
