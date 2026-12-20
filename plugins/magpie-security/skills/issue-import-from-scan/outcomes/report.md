<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-scan — the triage report

From Step D, as the skill carried it; `security-management issue-import-from-scan render-report` lays it out.

Emit one markdown report per scan: a one-line distribution, then a
per-bucket section with a row per finding (id, title, severity, grounding
citation, recommended action) and clickable references.

**Cross-scan processing report (multi-scan runs).** When more than one scan is processed, also produce a cross-scan **processing report**:
a per-scan outcome table, an aggregate disposition breakdown **with percentages**, a severity-vs-disposition analysis (how many flagged Medium/High findings survived triage as real vulnerabilities), and a short *"what the scanner is / isn't good for"* assessment.
This is what goes to the report store and the optional report-back PR.

## Publishing it

Only when Step D's `<sm> report-store` printed `publish: true`, through the store it names
([the report-store contract](../../../../../tools/report-store/README.md)):

- **`github-wiki`** (`private`): pick a name, a slug of `[a-z0-9-]`, up to 80 characters (`scan-<yyyy-mm-dd>-<scan>`).
  Write the title, one line, to `<workspace>/report-title.txt` and the report to `<workspace>/report.md` (the vetted-ops workspace), then run
  `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-import-from-scan wiki-page-put <name> <workspace>/report-title.txt <workspace>/report.md`.
  It refuses unless `<tracker>` is private with its wiki enabled, and prints `{"url", "revision"}`.
  To update the report later, run it again with the same name and title.
  `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-import-from-scan wiki-page-get <name>` reads a page back, and `wiki-page-list` in its place lists them.
- **`gist`** (`shareable-secret`): only after the scrub is clean, run the printed `argv` as it stands (a secret gist; never add `--public`). The gist is the portable, shareable artifact.
- **`local`**: nothing to publish; the file in `<scratch>` is the record, and you say where it is.
