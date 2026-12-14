<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [`tools/security-model/`](#toolssecurity-model)
  - [Prerequisites](#prerequisites)
  - [What this is](#what-this-is)
  - [Today's implementations](#todays-implementations)
  - [Other tools considered](#other-tools-considered)
    - [Consumers](#consumers)
  - [Interface](#interface)
    - [The model](#the-model)
    - [`prepare(scope) to draft`](#preparescope-to-draft)
    - [`backtest(draft, corpus) to routed`](#backtestdraft-corpus-to-routed)
    - [`verify(model) to {grade, gaps}`](#verifymodel-to-grade-gaps)
    - [`update(model, decisions) to proposals`](#updatemodel-decisions-to-proposals)
    - [`route(model, finding) to {disposition, citations}`](#routemodel-finding-to-disposition-citations)
    - [`export(model) to companion`](#exportmodel-to-companion)
  - [Skills that consume this contract](#skills-that-consume-this-contract)
  - [Configuration](#configuration)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# `tools/security-model/`

**Capability:** contract:security-model

**Kind:** interface

**Vendor:** agnostic

## Prerequisites

- **Runtime:** None — this directory is a Markdown contract spec; no executable code ships here.
  It is read by the framework, not run.
- **CLIs / credentials / network:** Provided entirely by the resolved implementation, the one `security_model.implementation` names (see [Configuration](#configuration)).
  The built-in implementation needs only network access to the published rubric it follows.

## What this is

The framework's **security-model** contract: the seam between the security skills that write, check and use a project's threat model, and whatever produces and maintains that model.

A security model states a project's implicit security contract:
what it assumes about its inputs and environment, what it guarantees, which properties it disclaims, and which recurring reports are known non-findings.
The security skills depend on it twice over.
[`security-model-prepare`](../../plugins/magpie-security/skills/model-prepare/SKILL.md), [`security-model-verify`](../../plugins/magpie-security/skills/model-verify/SKILL.md) and [`security-model-update`](../../plugins/magpie-security/skills/model-update/SKILL.md) write and maintain it;
[`security-issue-triage`](../../plugins/magpie-security/skills/issue-triage/SKILL.md) and its siblings route incoming reports through it.

This contract fixes the **actions** an implementation performs and the **minimal interface** a model must expose for those skills to use it.
It does not fix the model's full section structure:
an implementation brings its own format and conforms by mapping its sections onto the interface below.
That keeps the choice of rubric and tooling with the project, as [vendor neutrality](../../docs/vendor-neutrality.md) requires.

Around every action the Magpie skills keep what is theirs:
scope and consent, the confirmation before anything is written, the pull request that proposes the model, and the scrub of what goes into a public document.
An implementation produces content; it never publishes it.

## Today's implementations

| Implementation | `security_model.implementation` | Vendor | Actions | Status |
|---|---|---|---|---|
| [Built-in, rubric by URL](../security-model-built-in/) | `built-in` | — | All, by the Magpie security skills following the published rubric the project names | Default |
| [Alpha-Omega threat model](../security-model-alpha-omega/) | `alpha-omega` | Alpha-Omega | `prepare` (the `threat-model` orchestrator over recon, surface, interview and authoring), `backtest` (`threat-model-backtest`), `route` (`threat-model-triage`), `export` (`threat-model-sidecar`); `verify` and `update` resolve to built-in | Complete, through the built-in fallback |

An implementation need not cover every action itself: the actions it lacks resolve to `built-in`, so a project never loses an action by choosing one, and the combination is a complete implementation.
The Alpha-Omega rubric's §1.1–§1.19 structure is the format the built-in implementation follows by default, and the one the section numbers in the security skills cite.
It is one conforming format, not the contract.

## Other tools considered

None of these is wired in. Each was checked against the actions and the model interface above.

| Tool | Licence | Role | Why not an implementation |
|---|---|---|---|
| [Threagile](https://threagile.io/) | MIT | Candidate partial implementation: `update`, `route` and `export`, the rest built-in | Its YAML model's `risk_tracking` gives each risk one status from a closed set (`false-positive` and `accepted` carry a justification, ticket, date and checker), the nearest match to known non-findings and dispositions. But it is keyed by Threagile's own generated risk IDs, so routing a report means mapping it to one first; it has no rubric pin, disclaimed properties or open-question structure; and its 1.0.0 release, which rewrites custom rules, is unreleased. Revisit when it ships. |
| [pytm](https://github.com/OWASP/pytm) | MIT | `export` target only | A Python model-as-code framework with `--json`, diagram and report output, but no completeness check, dispositions or intake. Its threat conditions are run with `eval()` when a model or threats file is loaded, so a pytm file is code: the skills may write one, never read one back. |
| [OWASP Threat Dragon](https://owasp.org/www-project-threat-dragon/) | Apache-2.0 | `export` format candidate (diagrams) | A diagramming application with a JSON-schema model and no CLI or headless mode; its threat status classifies threats inside a model, not incoming reports. |

### Consumers

Tools that take a copy of the model rather than maintaining it, through `export`:

| Consumer | How |
|---|---|
| Anthropic OSS Scanner | [`security-submit-to-oss-scan`](../../plugins/magpie-security/skills/submit-to-oss-scan/SKILL.md) writes the scanner's `threat_model.md` from the model |
| [Claude Security](https://github.com/anthropics/claude-plugins-official) (Anthropic, proprietary) | Its scans read `.claude-security/threat-model.md`, which `export` could write from the model's inputs, trust and assets. It cannot implement the contract: its `threat-model` skill runs only when the user starts it, writes its own format, and has no known non-findings or dispositions, and its scan is told to ignore out-of-scope and accepted-risk statements by design. |

## Interface

### The model

A conforming model exposes, wherever its format puts them:

- **A header with the rubric pin.**
  The model's status, its triage policy, and the rubric and implementation it was written or last checked against, as `<implementation> <version> @ <commit>` (or the published rubric's release and commit when written by URL).
  `verify` compares the pin with the implementation in use.
- **Provided properties.** The guarantees the project makes, each citable.
- **Disclaimed properties.** What the project explicitly does not guarantee, each citable.
- **Inputs and trust.** Each input the project accepts and the trust it places in it.
- **Known non-findings.** Recurring report patterns the maintainers have rejected, each with its justification.
  These come first in the routing precedence.
- **A closed disposition set** with a fixed precedence, which every report routes to exactly one of.
  It must distinguish at least: a valid finding; a valid hardening that is not a vulnerability; behaviour by design because a property is disclaimed; a report outside what the model covers; a known non-finding; and a gap in the model itself.
- **Open questions.** What the model does not yet answer, each with a proposed answer for the maintainers to ratify.

The section that holds each item is the implementation's to choose; its documentation maps them.

### `prepare(scope) to draft`

Produce a first model for the repositories in scope: orient, analyse the attack surface, put the inferred claims to the maintainers as questions, and author the draft.
The caller supplies the scope and runs the consent conversation first; the draft comes back for review, never committed by the implementation.

### `backtest(draft, corpus) to routed`

Route historical findings through a draft *blind*, each to exactly one disposition, and report where the draft disagrees with how the team resolved them.
A draft that cannot route the corpus uniquely is not ready for sign-off.

### `verify(model) to {grade, gaps}`

Check a model against its rubric: missing items of the interface, a stale rubric pin, claims the code no longer supports.
Gaps are proposals; a soft gap never changes the grade.

### `update(model, decisions) to proposals`

From reports the team has decided, propose additions:
known non-findings (only from a recurring disclaimed-property close, never from a single one), disclaimers for the maintainers to ratify, answers to open questions.
Never widen a claim to resolve a conflict.

### `route(model, finding) to {disposition, citations}`

Assign one incoming report, scanner hit or other finding exactly one disposition, with the model sections it rests on.
Used by triage and invalidation; the decision stays with the security team.

### `export(model) to companion`

Emit the model's machine-readable companion, for automated triage and for scanners that take a threat-model summary.

## Skills that consume this contract

| Skill | Actions used |
|---|---|
| [`security-model-prepare`](../../plugins/magpie-security/skills/model-prepare/SKILL.md) | `prepare`, `backtest` |
| [`security-model-verify`](../../plugins/magpie-security/skills/model-verify/SKILL.md) | `verify` |
| [`security-model-update`](../../plugins/magpie-security/skills/model-update/SKILL.md) | `update`, `backtest` (the regression check) |
| [`security-issue-triage`](../../plugins/magpie-security/skills/issue-triage/SKILL.md), [`security-issue-invalidate`](../../plugins/magpie-security/skills/issue-invalidate/SKILL.md), [`security-issue-import-from-scan`](../../plugins/magpie-security/skills/issue-import-from-scan/SKILL.md) | `route` |
| [`security-submit-to-oss-scan`](../../plugins/magpie-security/skills/submit-to-oss-scan/SKILL.md) | `export` |

Evidence for `update` can also come from skills outside the contract:
[`repo-health-workflow-security-audit`](../../plugins/magpie-repo-health/skills/workflow-security-audit/SKILL.md) and [`repo-health-dependency-vulnerability-audit`](../../plugins/magpie-repo-health/skills/dependency-vulnerability-audit/SKILL.md) findings, routed through the model like any report.
A pull request that changes a model can take a second read from [Magpie's adversarial review](../adversarial-review/README.md), as any other change.

## Configuration

A project names its implementation in `<project-config>/security-model.md`:

```yaml
security_model:
  implementation: built-in   # built-in | alpha-omega
  rubric: https://github.com/alpha-omega-security/threat-model   # the published rubric built-in follows
```

Selection is declarative:
the skills call the actions, and the resolution to an implementation happens at the contract boundary.
An implementation installed in the session but not named here is not used.
Adding an implementation is a new row in [Today's implementations](#todays-implementations) and its mapping of the interface, not a change to the skills.
