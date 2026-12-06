<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-triage — selectors and flags

Read from [`SKILL.md` *Inputs*](SKILL.md#inputs) when the invocation carries more than bare `triage`.

| Selector | Resolves to |
|---|---|
| `triage` (default) | every open issue carrying `needs triage` |
| `triage #NNN`, `triage 212`, `triage #NNN, #MMM`, `triage #NNN-#MMM` | specific issues by number (verbatim — no resolution) |
| `triage scope:<label>` (a `scope_detection.labels` label in [`project.md`](../../../../<project-config>/project.md)) | subset by scope label, for scoped batches split across triagers |
| `triage CVE-YYYY-NNNNN` | that allocated CVE's tracker, with `--retriage` when a passed-triage decision needs re-litigating |
| `--retriage` (flag) | also include trackers whose `needs triage` is gone but whose new activity warrants a fresh proposal (a substantive reporter follow-up, a sibling vector changing the read on an `INVALID` close). Needs one of the selectors above: the skill never re-triages everything. |
| `--no-preflight` (flag) | bypass the Step 2 [pre-flight skip](gather.md#pre-flight-skip--trackers-awaiting-reaction) and classify every resolved tracker, as `security-issue-sync`'s opt-out does; for a trust-but-verify sweep after a rule change. |
| `--fast-track` (flag) | also offer eligible `INVALID` / `INFO-ONLY` / `DEFENSE-IN-DEPTH` / `PROBABLE-DUP` trackers as fast-tracks the operator decides per item, then run the sibling skill in the same pass: [`fast-track.md`](fast-track.md). Off by default; `security-issue-sync`'s bulk chain turns it on. |
