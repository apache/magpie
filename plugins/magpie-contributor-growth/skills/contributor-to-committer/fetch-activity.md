<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# contributor-to-committer — Fetch contributor activity

## Step 2 — Fetch contributor activity

Run [`contributor-metrics`](../../../../tools/contributor-metrics/README.md) to collect `<login>`'s activity on `<upstream>` over `<window>` months ending today.
Write the configured `automated_pushback_phrases` to a tempfile, one per line, and — when the roster is available — the maintainer handles to another, whitespace-separated:

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/contributor-metrics/uv-cache" uvx --from ~/.claude/magpie/security-tools/contributor-metrics contributor-metrics fetch \
  --repo <upstream> --login <login> --end <today> --months <window> \
  --phrases-file <scratch>/phrases.txt --maintainers-file <scratch>/maintainers.txt \
  --out <scratch>/items.json
```

`fetch` starts `gh` itself, which does not work inside the sandbox, so give the user that command to run in their own terminal, with absolute paths.
Keep `UV_CACHE_DIR` and the installed plugin's copy exactly as above; without the `magpie-security-tools` plugin, use `tools/contributor-metrics` in the user's own checkout of the framework, never the project's `.apache-magpie/` snapshot.

PRs and reviews come from the code host (`contract:change-request` → `list_authored`, `list_reviews_given`); issues from the tracker (`contract:tracker` → `list_filed`, `list_triaged`, `list_commented`).
When `<project-config>/issue-tracker-config.md` declares a tracker other than `<upstream>`'s own issues, add `--tracker-config <that file>`, `--tracker-login <account>` when the candidate's account there differs (ask the maintainer, or take it from `contributor-identity-map`), and `--tracker-maintainers-file` with the maintainers' accounts there.

- Exit `2` means `<login>` (or the tracker account, or the tracker configuration) is invalid: stop and report it.
- Exit `1` means a backend failed: stop and show its error.

The tool collects five streams — PRs authored, issues filed, reviews given (on GitHub, from its contributions record), threads commented, and issues triaged (other people's issues the candidate commented on or, where the tracker records it, re-labelled, re-prioritised or moved through the workflow) — at most 300 results each, every item dated by the candidate's own activity inside the window.
It marks a review **substantive** when its body is longer than 100 characters or it carries a line comment, checking every reviewed PR.
A stream listed in `caps_hit` returned more results than were fetched: record its counts as minimums and note the cap in the brief.
The handle reaches the code host only through a tempfile the tool writes, never a shell argument.

Each item in `items.json` carries a link, its kind, dates, area labels, and a `pushback_candidate` link when a maintainer comment on it contains a known pushback phrase.
No comment bodies are in the file.
