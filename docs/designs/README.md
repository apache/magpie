<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Designs](#designs)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Designs

Design documents for changes that are in flight or recently landed. Each one
records what was decided and, more usefully, what was rejected and why — the
alternatives section is the part that saves the next person the argument.

A design here is not a promise that the work shipped as described. Each
carries a status line; read that first, and take seriously any section naming
what was designed and deliberately not built.

| Design | Status |
|---|---|
| [Install, adopt, upgrade](2026-09-13-install-adopt-upgrade.md) | Built, bar two items it names |
| [Body-owned configuration layers](2026-09-17-body-owned-config-layers.md) | Proposed — depends on the Incubator PMC and ComDev |
| [Reproducible releases](2026-09-20-reproducible-releases.md) | Built (apache/magpie#1296); the ASF automated-signing path and the ATR SWHID comparison await first use |
| [Reconciliation tracking for marketplace installs](2026-09-21-marketplace-reconciliation-tracking.md) | Built, bar seven items it names |
| [Adversarial review by other models, before every PR](2026-09-23-adversarial-review.md) | Built (apache/magpie#1368 and the PRs stacked on it) |
| [Security tracker backends: GitHub, local files, private Jira](2026-10-15-security-tracker-backends.md) | Built; evals and pilots outstanding |
| [One state summary instead of many nudges in a bulk sync](2026-11-26-issue-sync-bulk-summary-email.md) | Built; a model-graded eval for the new report field outstanding |
| [Batches of private-tracker writes — one confirmation per batch](2026-11-26-vetted-ops-batch-tracker-writes.md) | Built; adoption by the remaining tracker-writing skills and the setup skills outstanding |
| [A protected uv cache for vetted operations](2026-12-08-vetted-ops-uv-cache.md) | Partially built: launcher and cache ship; call-site migration outstanding (#2176) |
| [Repository hardening in the repo-health family](2026-12-12-repo-hardening.md) | Proposed; tasks tracked in [apache/magpie#2885](https://github.com/apache/magpie/issues/2885) |
| [OpenSandbox as the whole-agent boundary for 1.0](2026-12-08-opensandbox-integration.md) | Proposed; phase 1 launch-shape docs landed, tracks #2551 |
| [Release branches, review rules and a versioned site](2026-12-14-release-branches-and-versioned-site.md) | Proposed, for discussion on `dev@` |
| [Cloud audit wiring: the hardening audit runs the cloud checks](2026-12-23-cloud-audit-wiring.md) | Accepted; built for AWS; Google Cloud and Azure inputs outstanding |
| [Trusted publishing from a signed tag, in repository hardening](2026-12-20-trusted-publishing-hardening.md) | Proposed; tasks tracked as sub-issues of [apache/magpie#2885](https://github.com/apache/magpie/issues/2885) |

One document per subject, describing the result rather than the phases it was
built in.
Plans are never committed.
The task list for building a design goes in a GitHub tracking issue, one sub-issue per task,
and the design links to that issue.
A reader arriving later wants the decision and the rejected alternative, not the task list that
got there, and the issue keeps the task list.

These sit outside [`tools/spec-loop/specs/`](../../tools/spec-loop/specs/),
which is the durable record of what the framework guarantees. A design argues
for a change; a spec states what the shipped system does. When the two
disagree, the spec is right.
