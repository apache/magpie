<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Walking the plan

Step 6 of [`hardening-guide`](SKILL.md) in detail.
Take the measures still `pending` or `in_progress` in plan order, one at a time; the `recap` of the last command names the next one.

## Explaining a measure

Read the measure page `../hardening-audit/checks/<ID>.md` and its category page `learn/categories/<CAT>.md`, where `<CAT>` is the ID's middle part.
Strip everything between `<!-- asf-only -->` and `<!-- /asf-only -->` unless the profile is `asf`, and never show `ASF.md` outside it.
The page's `## Why it matters` section has four labelled parts: **What it is**, **What it protects**, **If you skip it**, **Before you turn it on**.
Each part opens with one sentence that stands alone.

Lead with the ID and the page title, the level, and for an UNKNOWN measure the summary row's `confirm` text.
Then, by depth:

- **`full`:** all four parts in full.
  The first time a category comes up in the session, show its category page before the measure.
  Explain each glossary term the text uses on its first use in the session, with the whole entry.
- **`targeted`:** the first sentence of each part.
  For each term from [`learn/glossary.md`](learn/glossary.md) the text uses whose slug is not in `known_terms`, add the entry's first sentence on its first use in the session only.
- **`brief`:** only the first sentence of **If you skip it**.

A term "is used" when the text names it by its entry heading or an evident variant (`ruleset` for *Branch ruleset*, `CODEOWNERS` for *Code owners*).
Keep a list of the terms already explained in this conversation; after a resume, start it empty.

**A page without `## Why it matters`.**
Show its title and the line under it, and under `full` or `targeted` the first paragraph of its category page,
and say: *the detailed explanation of this measure is not written yet.*
Never write the missing parts yourself.

## How the change is made

Say in one or two sentences how this measure is changed under the current profile, from the summary row's `route` and the measure page's *Change routes*:

- a file change (workflow, `dependabot.yml`, `CODEOWNERS`, `SECURITY.md`), made as one local commit and a pull request draft;
- a settings write, under `self-admin`, each one confirmed and read back;
- a request to the repository or organisation admins, under `delegated`, as a draft the maintainer sends;
- under `asf` only: an INFRA ticket draft, or an `.asf.yaml` change;
- a cloud draft (Terraform or OpenTofu), never applied by Magpie;
- a trusted-publishing workflow draft, with steps the release managers take;
- or, where `hardening-apply` has no recipe, what the maintainer does by hand, from the page.

Under `full`, add what the **Before you turn it on** part means for this repository in practice (who needs to act first, what to warn the team about).

## The question

Ask one structured question:

- *Do it now* — hand the measure to `hardening-apply` (below).
- *Skip for now* — `repo-hardening-guide mark --measure <ID> --status skipped --note "Skipped for now."`.
- *I want to opt out* — see below.
- *Explain more* — see below.
- *Pause here* — follow [Pausing](pause-and-resume.md#pausing).

For an UNKNOWN measure, add *It is already in place*: mark it `skipped` with the note "Reported in place; the audit could not read it.", and say the next audit, run with more access, can confirm it.

**Explain more.**
Show the next depth for this measure (`brief` → the `targeted` text, `targeted` → the `full` text, `full` → the whole measure page and the glossary entries it uses), then ask the same question again.
If the maintainer asks to keep that depth for the rest of the session ("explain more from now on", or "explain less"), save it with `repo-hardening-guide set-learning --depth <depth>`, passing every saved known term again with `--known-term` (the command replaces the list).

**I want to opt out.**
Ask for the reason, and optionally a date to revisit it.
Show the entry the maintainer would add under `repo_health:` → `hardening:` → `opt_out:` in `repo-health-config.md`, committed for the project or in their personal copy for themselves:

```yaml
opt_out:
  <ID>:
    reason: "<their reason>"
    until: <YYYY-MM-DD>
```

Write nothing; then `repo-hardening-guide mark --measure <ID> --status opt-out-proposed --note "Opt-out entry shown; the maintainer adds it."`.
Once the entry is in the configuration, the next audit shows the measure OPTED-OUT and reconcile drops it from the plan.

## Batching measures that share a route

`hardening-apply` makes all file changes in one commit, all settings writes from one plan, and the cloud and publish drafts per provider and release setup.
When the maintainer picks *do it now* and later measures in the plan share that route (for example several workflow file recipes, or several ruleset settings), offer once:
walk those measures now, one after another, each explained at the saved depth with its own question, and apply the ones picked together in one `hardening-apply` run.
Batch only on a yes; otherwise apply this measure alone.
Never batch across routes, and never include a measure the maintainer did not pick.

## Handing a measure to hardening-apply

1. `repo-hardening-guide mark --measure <ID> --status in_progress` for each measure in the run.
2. Run [`hardening-apply`](../hardening-apply/SKILL.md) with those measure IDs as its arguments, from its Step 1, using the summary from Step 4 of this session.
   Every question it asks stays its own: the diff, the settings plan, each write, the commit, the pull request title and body, each draft.
   The guide never answers one for the maintainer and never shortens its steps.
3. Record the outcome for each measure, with a note of at most 120 characters and no secret value:

| What happened in `hardening-apply` | `--status` | `--note` |
|---|---|---|
| Commit made and pull request opened | `applied` | `Pull request <number> opened.` |
| Commit made, pull request not opened | `applied` | `Local commit on <branch>; pull request not opened.` |
| Settings written and read back | `applied` | `Setting written and read back.` |
| Request or ticket drafted | `applied` | `Request drafted for <recipient>; not sent by Magpie.` |
| Cloud or publish drafts written | `applied` | `Drafts written in <directory>; not applied.` |
| The maintainer declined at one of its questions | `skipped` | `Declined at the apply step.` |
| A step failed, or the run stopped halfway | `in_progress` | what is done and the step that stopped, e.g. `Commit made; push failed.` |
| The maintainer paused inside it | `in_progress` | what is done so far; then [Pausing](pause-and-resume.md#pausing) |

`applied` is not `verified`: only a later audit that reads the measure as PASS marks it verified, through reconcile.
Then go to the next measure; when none is left, go to Step 7 of the skill.
