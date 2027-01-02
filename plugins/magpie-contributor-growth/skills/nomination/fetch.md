<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Fetch

Contributor activity comes from [`contributor-metrics`](../../../../tools/contributor-metrics/README.md), the deterministic counting tool this family shares.
The skill never counts by hand; it runs the tool, confirms the judgement calls the tool leaves to it, and reads the numbers back.

---

## Run `contributor-metrics fetch`

Write the configured `automated_pushback_phrases` to a tempfile, one per line, and the roster handles (when the Apache Projects MCP or `pmc-roster.md` supplied them) to another, whitespace-separated:

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/contributor-metrics/uv-cache" uvx --from ~/.claude/magpie/security-tools/contributor-metrics contributor-metrics fetch \
  --repo <upstream> --login <login> --end <today> --months <window> \
  --phrases-file <scratch>/phrases.txt --maintainers-file <scratch>/maintainers.txt \
  --out <scratch>/items.json
```

`fetch` starts `gh` itself, which does not work inside the sandbox, so give the user that command to run in their own terminal, with absolute paths.
Keep `UV_CACHE_DIR` and the installed plugin's copy exactly as above; without the `magpie-security-tools` plugin, use `tools/contributor-metrics` in the user's own checkout of the framework, never the project's `.apache-magpie/` snapshot.

PRs and reviews come from the code host (`contract:change-request`); issues from the tracker (`contract:tracker`).
When `<project-config>/issue-tracker-config.md` declares a tracker other than `<upstream>`'s own issues, add `--tracker-config <that file>`, `--tracker-login <account>` when the candidate's account there differs (ask the nominator, or take it from `contributor-identity-map`), and `--tracker-maintainers-file` with the maintainers' accounts there.

- Exit `2` means `<login>` (or the tracker account, or the tracker configuration) is invalid: stop and report it.
- Exit `1` means a backend failed: stop and show its error.

**Injection guard**: `<login>` is contributor-supplied data.
The tool validates it against the GitHub handle grammar and passes it to the code host only inside a search string written to a tempfile, never as a shell argument.
Do not construct any other command that interpolates `<login>` into a shell argument.

---

## What it collects

| Stream | Dated by | Item kind |
|---|---|---|
| PRs authored | creation inside the window; counted as merged only when merged by the window end | `pr` |
| Issues filed | creation inside the window | `issue` |
| Reviews given | the candidate's first review inside the window (from GitHub's contributions record); substantive when a review body is longer than 100 characters or carries a line comment — every reviewed PR is checked | `review` |
| Threads commented | the candidate's own first comment inside the window | `thread` |
| Issues triaged | as threads, on issues opened by someone else; on a tracker that records it, also a label, priority or workflow change | `triage` |

Nothing the candidate did after the window end is counted, which matters when `calibrate` measures a nominee as of their vote date.
PR and review items carry their labels, which `score` turns into areas using `area_label_prefix`; work with no area label shows as an `(unlabelled)` row.
Item ids are per kind — the same PR can appear as `pr-N`, `review-N` and `thread-N` — so classify each id you mean to discount.

---

## Budget and caps

Each stream fetches at most 300 results.
A stream in `caps_hit` returned more than that: record its counts as minimums and surface a warning, so the maintainer knows the number is a floor.
Any `notes` in `metrics.json` — threads whose dates could not be checked, an out-of-range setting — go into the brief as well.

---

## Month bucketing

The monthly timeline for [`assess.md`](assess.md) is the `timeline` field of `metrics.json`, zero-filled from `<since>` to `<end>`.
Items that [`automated-contributions.md`](automated-contributions.md) weighs at `0` are left out of it.

---

## Conversation fetch for the discount

The tool fetches the conversation on the 50 most recent authored PRs and issues, the 20 most recent reviewed PRs, and the 100 most recent comment threads, and sets `pushback_candidate` to the first maintainer comment containing a known pushback phrase.
A candidate is a pointer, not a verdict.
Read the linked comment and its thread and confirm `P` or `C` by the rules in [`automated-contributions.md`](automated-contributions.md) — within its budget — and classify restatements there too.
Then run `contributor-metrics score` with the confirmed classes, as [`SKILL.md` § Step 4](SKILL.md#step-4--assess) describes.
