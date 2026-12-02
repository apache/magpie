<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-scan — per-source report destinations

From *Inputs — sources*.

Each scan's per-source report destination is resolved below; the report store
and the optional report-back PR (Step F) are produced *in addition*.

| Per-scan source | How to read it | Per-scan report destination |
|---|---|---|
| A **GitHub issue** (e.g. `<scan-repo>#NN`) | Read the issue body + comments for the scan report folder URL(s) | Propose posting the triage report **as a comment on that issue** (draft → confirm → post) |
| A **scanner disclosure email** (Gmail message, or a saved `.eml`) | `oauth-draft-fetch-message` → `<sm> parse-email` into a scan folder ([email-delivered scans](../../../../../tools/scan-format/README.md#email-delivered-scans)) | The mail is private: before disclosure the report goes only to a `private` report store (`github-wiki`), with no per-source post; with any other store it stays a local file; a reply to the sender is drafted only on the operator's request |
| A **Claude Security report directory** (`CLAUDE-SECURITY-<timestamp>/`, local) | `<sm> parse-claude-security --source <dir> --out-dir <scratch>/<scan>` into a scan folder ([adapters](../../../../../tools/scan-format/README.md#todays-adapters)) | A scan of your own checkout is as private as a disclosure email: before disclosure the report goes only to a `private` report store (`github-wiki`), with no per-source post; with any other store it stays a local file |
| A **report folder** (local path or tree URL) | Read it via the scan-format adapter | Write the report to **`issue_analysis.md`** in that folder (read-only remote tree → local copy, or fold into the report-back PR) |
