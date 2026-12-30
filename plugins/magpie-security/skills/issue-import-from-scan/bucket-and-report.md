<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-scan — bucket the findings and produce the report

## Step C — Bucket each finding by proposed disposition

Map every finding into exactly one bucket (these mirror the six triage
classes; a scan skews heavily toward the last four). Each non-trivial
disposition **must carry its grounding** — the Security-Model quote, the
precedent tracker, or the fixing PR/commit.

| Bucket | When | Confirmed action |
|---|---|---|
| **PR-worth (real code, non-CVE)** | Genuine bug / hardening below the CVE bar | **Propose per entry; operator opens a PR or skips.** Never a tracker. |
| **Import-as-tracker (CVE-worthy)** | Genuine Security-Model violation by an in-scope (non-trusted-role) attacker | The **only** bucket that creates a tracker: a `Needs triage` tracker per finding (Step 7 of [`security-issue-import`](../issue-import/SKILL.md)) |
| **Defense-in-depth** | Fact-correct but outside the model boundary, or release check `never-released` | Same as PR-worth — propose per entry, PR-or-skip, never a tracker |
| **By-design / INVALID** | Cite the Security-Model section / reject pattern / closed-invalid precedent | No action; recorded in the report |
| **Duplicate** | Overlaps an existing tracker / allocated CVE | Link it; no new tracker |
| **Already-fixed** | A merged/open PR (or a commit since the scan's commit) addresses it; an open PR only when its diff was rated `addresses` ([open-work check](open-work.md)) | Note the PR/commit, and whether it is merged; no action |

`<sm> bucket-action --bucket <bucket>` prints what a bucket allows: `creates_tracker` is true **only** for `import-as-tracker`, and `action` is `tracker`, `pr-or-skip` or `none` — the code enforces Golden rule 3.

## Step D — Produce the triage report (`.md`), publish it to the report store

Write the findings (`id`, `title`, `severity`; `scans[]` of `{name, findings}` for several) and each one's Step C `{bucket, grounding}` by id to two files and run
`<sm> render-report --findings <file> --buckets <file> --title "<title>"` ([the report's shape](outcomes/report.md)): per scan a distribution line and a row per finding in its bucket's section;
a by-design, duplicate or already-fixed row without grounding is refused.
For several scans it adds the **cross-scan processing report** (per-scan outcomes, the aggregate breakdown **with percentages**, severity vs disposition);
you add the *"what the scanner is / isn't good for"* assessment at its marker.

**Publish through the [report store](../../../../tools/report-store/README.md), never a backend's command of your own.**
Write `report_store` from `<project-config>/project.md` as JSON to `<scratch>/report-store.json` (no file when the key is unset: the store is then `local`) and run
`<sm> report-store --config <scratch>/report-store.json --source <public|private> --title "<title>" --report <report.md>`;
a scanner disclosure email is a `private` source, a scan repository or report folder a `public` one.
**A report built from a private source goes only to a `private` store** (`github-wiki`, the tracker's own wiki).
With any other store `publish` is false: keep it as a local file in `<scratch>` and say where, with no per-source post, whatever else the run includes.
A secret gist is readable by anyone holding the link, and the scrub cannot recognise an embargoed finding by its title.
When `publish` is true, publish as [the report's recipes](outcomes/report.md#publishing-it) say, after the Golden rule 4 scrub when `scrub_required` is true, and surface the URL.
