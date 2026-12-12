<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-invalidate — defense-in-depth: fix or close

## Choose the defense-in-depth outcome

A `DEFENSE-IN-DEPTH` decision means the report is real hardening, outside the Security Model: no CVE and no advisory, but usually still worth a public fix.
`defense-in-depth` therefore has two modes, and one of them has a variant:

| Request | Outcome | Labels | Tracker | Board | Next |
|---|---|---|---|---|---|
| `as defense-in-depth fix` | `fix` | add `defense-in-depth`; remove `needs triage`; keep the scope label and `pr created` / `pr merged`; never `wontfix` | stays **open** | stays on the board | `security-issue-fix <N>` writes the public hardening PR |
| `as defense-in-depth close` | `close` | add `defense-in-depth`, `wontfix`; remove `needs triage`, the scope label, `pr created` / `pr merged` | closed as `not planned` | archived | file the public hardening PR (normal-process work, no CVE) |
| `as defense-in-depth close` on a tracker with `pr merged` **and** a recorded fix PR | `landed` | add `defense-in-depth`; keep `pr merged`; remove `needs triage`, the scope label, `pr created`; never `wontfix` | closed as `completed` | archived | none: terminal |

Plain `as defense-in-depth` takes `invalidate.defense_in_depth_default` from `<project-config>/project.md` (`fix` or `close`), and `fix` when it is unset.
`invalidate proposed` uses the same default for every agreed `DEFENSE-IN-DEPTH` tracker.
`<sm> selector` prints the mode as `did_mode` (with `did_mode_source`: `selector`, `config` or `default`), and `<sm> consensus` puts it on each agreed `defense-in-depth` entry.

The *recorded fix PR* is the first PR URL in the *PR with the fix* body field: `<sm> import-path` prints it as `fix_pr`.
Pass `did_mode` and `fix_pr` to `<sm> labels` and `<sm> apply-plan`; they print the `outcome` (`fix`, `close` or `landed`), whether the run `closes` and `archive`s, and the `close_reason`.
Pass that `outcome` to `render-close`, `render-rollup` (with `number`, and `fix_pr` when `landed`), `draft-plan` and each `render-recap` item.
`pr merged` with no recorded fix PR is not a landed close: `<sm> labels` warns, and the run is the `not planned` close unless the user first records the PR with `security-issue-sync`.
Nor is a recorded fix PR without `pr merged`: `<sm> labels` warns too, because a PR that merged before any sync labelled it would otherwise close as `wontfix`.
Check the PR; if it merged, sync the tracker (or add `pr merged`) before closing, so the run is the landed close.

**Fix mode keeps the tracker open as no-CVE work.**
The tracker comment records the `defense-in-depth` disposition, says the hardening goes in through a public PR with no CVE and no advisory, and that the tracker stays open until it lands.
The rollup entry is *Defense-in-depth: hardening in progress (no CVE)*, with **Next:** `security-issue-fix <N>`.
`apply-plan` leaves out 6d (close) and 6e (board archive) and lists them under `skipped`; every other sub-step runs as written.
The reporter draft, where there is a reporter thread, says the report is hardening that will be fixed in a public change, with no CVE (`canned_default` from `draft-plan`).
From here [`security-issue-fix`](../issue-fix/SKILL.md) writes the PR without CVE steps, and [`security-issue-sync`](../issue-sync/SKILL.md) records it, moves `pr created` to `pr merged`, and once it merged proposes `security-issue-invalidate <N> as defense-in-depth close`.

**The landed close names the PR.**
The closing comment says the hardening landed in the fix PR, with no CVE and no advisory, and the rollup entry is *Closed as defense-in-depth (hardening landed)*.
6d closes with `--reason completed`, never `not planned`: the hardening was resolved, as a public fix.
Where there is a reporter thread, the draft tells the reporter the hardening landed in the public change.

**Close mode** without a landed PR is the `not planned` close of the rest of this skill, unchanged.

The Step 0 hard stops apply to every mode as written.
