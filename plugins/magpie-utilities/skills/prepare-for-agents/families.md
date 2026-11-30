<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Phase `families` — which skill families, for whom, and where

Read this in Step 3.
The family list, each family's skills and its pitch are in the [README's skill-family table](../../../../README.md#skill-families) and each family's `docs/<family>/README.md`; read them there rather than restating them.

## Who runs it decides where it goes

A family recommendation lands in one of three places, never more than one by default:

| Destination | What it means | Who decides |
|---|---|---|
| **Committed floor** (`setup adopt`) | Every contributor's agent loads it on clone and pays its always-on cost in every session. | The maintainers, together; this skill never proposes growing it. |
| **Maintainer's personal install** | Printed `plugin install` commands for the maintainer's own machine. Nothing committed. | The maintainer running this skill. |
| **Contributor docs** | A *"Working with an agent"* note in `CONTRIBUTING` naming the families useful to contributors, with their install commands. Opt-in per contributor. | Proposed in phase `docs`. |

The floor stays what `setup adopt` seeds unless the maintainer asks for more; then `setup adopt` states the cost and records the decision.
Always-on cost per skill: [`docs/mode-economics.md`](../../../../docs/mode-economics.md#always-on-skill-tokens).

## Signals → families

Recommend a family only on a signal the inventory or the forge shows; name the signal next to it.

| Signal | Family | Who runs it | Default destination |
|---|---|---|---|
| Contributors open PRs (any external PR in the last 90 days) | `magpie-pairing` (self-review before review is requested) and `pre-first-pr-check` from `magpie-pr-management` | contributors | contributor docs |
| PR queue a maintainer reviews | `magpie-pr-management` | maintainers | personal install |
| Open issues, bug reports, issue templates | `magpie-issue` | maintainers | personal install |
| `good first issue` or similar label, newcomer PRs | `magpie-mentoring` | maintainers | personal install |
| `.github/workflows/` present, dependency manifests, licence files | `magpie-repo-health`; propose `workflow-security-audit` first, because agent-authored PRs from forks run those workflows | maintainers | personal install |
| `SECURITY.md`, a private security list | `magpie-security` | security team only | personal install, **never the floor** (cost) |
| Committer elections, a PMC | `magpie-contributor-growth` | PMC only | personal install, **never the floor or the docs** (gaming risk, [`adopt.md`](../../../magpie-setup/skills/setup/adopt.md#magpie-contributor-growth-is-not-adoptable-by-default)) |
| Formal releases with votes (ASF) | `magpie-release-management` | release managers | personal install |

`setup` and `utilities` are always installed; never list them as a choice.

## Output of the phase

A table with one row per recommended family: the signal, who runs it, the destination, and for a personal install the exact command for the maintainer's agent (from [`docs/setup/marketplace.md`](../../../../docs/setup/marketplace.md)).
A family with no signal is not listed, so the table stays short.
On update, compare with what the `setup-status` skill shows installed, and list only the additions and the families whose signal has gone.
