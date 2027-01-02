<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [What each family solves](#what-each-family-solves)
  - [Start with the baseline](#start-with-the-baseline)
  - [The ten families](#the-ten-families)

<!-- END doctoc -->

# What each family solves

## Start with the baseline

Four plugins are the **strongly recommended** starting set. Take all four,
then add families against a problem you have today:

| Plugin | Why it is in the baseline |
|---|---|
| `magpie-setup` | **Install this one first — nothing else works without it.** It is what installs, upgrades, configures and adopts everything else, and it carries the secure-isolation skills that sandbox your agent. |
| `magpie-vetted-ops` | **Always installed.** The dispatcher the family skills run their GitHub reads and writes through: fixed, checked operations instead of free-form `gh` commands. Not a family and no skills of its own, so it adds no always-on context. |
| `magpie-agent-guard` | The deterministic pre-execution guard: a hook that inspects each shell command *before* it runs and denies the dangerous shapes outright. It is not a family and has no skills of its own — it is a safety net under whatever else you install. |
| `magpie-utilities` | `list-skills`, so you can see what is actually installed, plus skill authoring and a path to report framework bugs upstream. Small, and the thing you reach for when something is not behaving. |

This is not an arbitrary recommendation: it is exactly the set a project
commits as its **floor** when it adopts Magpie
([Installation or Adoption?](two-ways.md)). What a project recommends to
everyone who clones it is what you should have yourself.

Isolation belongs here too. It is not a plugin but a run —
[Step 3 of the quick start](../quick-start.md#step-3--isolate--guard)
— and it ships inside `magpie-setup`.

## The ten families

Skills ship in ten **families**. Install the ones that match a problem you have
today — you are not meant to take all of them.

| Plugin | Skills | The problem it solves | What it offers |
|---|---|---|---|
| `magpie-setup` | 12 | Your agent can read every credential on your machine, and you have no way to tell whether it is sandboxed right now. | A filesystem sandbox, a clean-env wrapper, a status line that shows sandbox state, and a red banner before any bypass. Plus install, upgrade, and drift checks. **You must install this one first** — it is what installs everything else. |
| `magpie-security` | 16 | Security reports arrive by mail and must be triaged, fixed, and disclosed on a clock — with nothing leaking early. | A 16-step lifecycle: intake from the mailbox, validity triage, canned responses, fix drafting, CVE allocation, advisory and publication. Drafts land in Gmail; nothing is ever sent for you. |
| `magpie-release-management` | 11 | An ASF release is a long checklist where one missed step invalidates the vote. | RC cut, RC verification (signatures, hashes, LICENSE/NOTICE, no stray binaries), the `[VOTE]` thread, the tally, promotion, `[ANNOUNCE]`, archive sweep, audit log. The agent never holds your signing key and never publishes. **ASF-specific.** |
| `magpie-pr-management` | 10 | The PR queue grows faster than you can read it, and the oldest ones quietly rot. | Queue triage into ready / needs-review / waiting-on-author, deep code review with blocking vs non-blocking findings, whole-stack review of stacked PRs, reviewer routing, merge-candidate screening, stale sweep, queue statistics, and shepherding your own PRs to merge. |
| `magpie-issue` | 9 | A backlog full of duplicates, unreproducible reports, and issues nobody has read in a year. | Triage with proposed labels, duplicate clustering, reproduction attempts across versions, fix drafting, reassessment of old issues, stale sweep, backlog stats, and project-board sync. |
| `magpie-repo-health` | 11 | Slow rot you only notice when it breaks: vulnerable deps, unpinned actions, licence drift, flaky tests, wasted CI runners. | Repository health audits plus fixes: dependency vulnerabilities, dependency licences, LICENSE/NOTICE compliance, Actions workflow security, obsolete runner labels, flaky-test patterns, CI runner usage, and how the repository itself is set up, with the file changes that tighten it. |
| `magpie-contributor-growth` | 9 | Contributors who have earned committership go unnoticed because nobody is tracking the signal. | Activity sweeps against a review threshold, readiness tracking, threshold calibration from past nominations, candidate screening, sentiment signals, nomination briefs for the PMC, committer / post-vote onboarding checklists, and a contributor identity map across chat and social channels. **ASF-specific.** |
| `magpie-utilities` | 8 | You want to discover, write, or maintain skills, prepare a repository for agentic contributions, sweep the framework before a release, or report a framework bug. | Skill discovery, authoring, maintenance and reconciliation, a pre-release consistency sweep, plus a path to report framework bugs upstream. **In the baseline.** |
| `magpie-mentoring` | 5 | Newcomers open one PR, hit a wall of unwritten conventions, and never come back. | First-contact welcome comments, plain-language explanations of an issue for someone new, ranked discovery of merged or open PRs worth studying, good-first-issue authoring, and a sweep that keeps that backlog honest. |
| `magpie-pairing` | 2 | You want the obvious problems found before a reviewer spends their time on them. | Local code review through a structured self-review of your diff or a multi-agent adversarial review that verifies its findings before reporting them. |
