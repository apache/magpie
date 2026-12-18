<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-triage — `render-proposal` input

Read from [`proposal-composition.md` Step 4](../proposal-composition.md#step-4--compose-proposal-comment).
Write one JSON file per tracker with the Write tool, then run `<sm> render-proposal --input <file>`.
The prose fields are the agent's; the tool only lays them out, checks them and links them.

| Field | What it holds |
|---|---|
| `tracker`, `number`, `workspace` | `<tracker>`, the issue number, the policy's vetted-ops `workspace` (absolute; `vetted-op-read policy` prints it); the comment file is `<workspace>/triage-<N>.md`, the only place the `issue-comment` operation reads a body from. `scratch` is still accepted as a fallback. |
| `class` | One of the six classes, or `UNCERTAIN` with `tentative_class`: the comment then opens with *"Low-confidence proposal, please challenge."* before the class line, per [`classification.md`](../classification.md#confidence-and-edge-cases). |
| `summary` | The one-paragraph technical summary, with the 2–3 sentence verbatim Security Model quote and its linked anchor ([Step 2.5](../security-model-and-precedents.md#step-25--apply-the-security-model-verbatim)) and any `precedent-signal` citations. |
| `model_url`, `model_file` | The Security Model URL from `<project-config>/security-model.md`, and the path of the copy of the model this run fetched and cached (Step 2.5). Every quote in `summary` followed by a link to `model_url` (quotes joined by `and` count as one citation) must appear verbatim in `model_file`, up to inline markup, quote style and whitespace; `[...]` splits a quote into fragments matched in order. A summary that links the model without `model_file` is refused, and so is a quote the model does not contain. |
| `severity` | A qualitative guess (*"my read is Medium-ish, team-scoring expected"*); a CVSS score, vector or `N/10` is refused. |
| `open_question` | The load-bearing open question the team scores after; omit when there is none. |
| `fix_shape` | The fix in one or two sentences, or the "why not" framing for INVALID / INFO-ONLY. DEFENSE-IN-DEPTH gains *"defense-in-depth fix is welcome via public PR; not a CVE."* when the text lacks it. |
| `action_items` | A list: two or more render as a numbered list, one as a sentence. |
| `handles`, `question` | The `<sm> mentions` picks (at most 3, on the roster, never the triager) and the question they are best placed to answer. |
| `roster`, `viewer`, `names` | The Step 0 roster handles, the triager's login, and the display name → handle map the bare-name scrub uses. |
| `canned_heading`, `canned_headings` | INFO-ONLY: the exact heading, checked against the headings of `canned-responses.md`. |
| `kept_tracker` | PROBABLE-DUP: the tracker to keep; the comment names `security-issue-deduplicate <kept> <N>` (kept tracker first). |
| `proposed_labels`, `label_maps`, `label_colors`, `tracker_labels` | Optional, when `tracker.board_fields` turns on Area or Product: at most one `{kind: "area", label}` and one `{kind: "product", label}`; `label_maps` is `{area: tracker.area_labels, product: {<scope label>: <product>}}`, `label_colors` is `tracker.board_swimlanes.label_colors`, `tracker_labels` is the `label-list` read (`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller security-issue-triage label-list`). Each label must be mapped, exist on the tracker and carry its kind's colour, or the render is refused; the comment then names them for `security-issue-sync` to apply once the team agrees. |
| `upstream`, `prs` | FIX-ALREADY-PUBLIC: each candidate PR's `number`, `author`, `state` and `date`; the reporter-reply draft of [`classification.md`](../classification.md#fix-already-public) is rendered from them, `merged` or `open since` per PR. |

The output carries `text`, `file`, `command` (`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller security-issue-triage issue-comment <N> <file>`), `replacements_made`, `linked_refs`, `unlinked_cves` and `model_quotes_verified` (the model quotes it checked).
`unlinked_cves` must be empty: link those CVE IDs in the prose per [`AGENTS.md`](../../../../../AGENTS.md#linking-cves) and render again.
A refusal exits `2` with `refused`: fix the input, never the rendered text.
