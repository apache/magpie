<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# The release check — was the affected code ever in a final release?

Code that never shipped in a final release is hardening, not a vulnerability users are exposed to:
it is fixed before the first release that would contain it, and gets no CVE.
This check answers that question from evidence, before a CVE is proposed.
[`security-issue-triage`](SKILL.md) runs it in Step 2 (item 7) and uses it in Step 3;
[`security-issue-import-from-scan`](../issue-import-from-scan/SKILL.md) uses it in Step C, and
[`security-cve-allocate`](../cve-allocate/SKILL.md) passes it to the Step 1 blocker checks.

The agent gathers the evidence; `security-management issue-triage released` decides.
The tool runs nothing: it reads the JSON file the agent wrote with the Write tool.

## 1. Name what to look for

- **`affected_paths`**: the file (or files) the report's code pointer names, as verified in Step 2, relative to the repository root.
  When the code moved, list every path it lived under.
- **`introducing_commit`** (optional, more precise): the commit that added the affected code,
  when the report, the linked PR or `git -C <clone> log --format=%H -S '<identifier>' -- '<path>'` names one
  (the identifier must match `^[A-Za-z_][A-Za-z0-9_.]*$` and the path the rule in Step 3; otherwise skip the lookup).

A path that exists in a release is read as *present*, even if the vulnerable change came later,
so the check errs towards `released`, never towards dropping a CVE.
With neither a path nor a commit to name, skip the rest: the verdict is `unknown`.

## 2. List the final releases

List the upstream release tags with this skill's own vetted read, never the local clone's tags:
a stale clone that lacks the newest release would make code that shipped look unreleased.

- `tags <prefix>` lists every upstream tag under a non-empty prefix (`v` for `v1.2.3`); an empty prefix is refused.
  For release tags with no prefix (`1.2.3`), run it once per leading digit, `0` to `9`, and pass all the refs together.
  Pass the refs it prints as they are; the tool strips `refs/tags/`.
- `release-list` lists the last 100 GitHub releases; use its `tagName`s when the project publishes GitHub releases.
  When it returns 100 entries the list may be cut off, so pass `releases_capped: true`:
  the verdict can then be `released` or `unknown`, never `never-released`.

The caller is the running skill's own (`security-issue-triage`, `security-issue-import-from-scan`, `security-cve-allocate`):

```bash
uv run --project ~/.claude/magpie/vetted-ops vetted-op-read --caller <running skill> tags <prefix>
uv run --project ~/.claude/magpie/vetted-ops vetted-op-read --caller <running skill> release-list
```

A refusal naming the caller is a missing grant (`tags` and `release-list` in the project's vetted-ops policy):
report it, and go on with an empty `releases` list, which makes the verdict `unknown`; never borrow another skill's caller.
Without the secure setup, `gh api repos/<upstream>/git/matching-refs/tags/<prefix> --jq '.[].ref'` is the same read.

The tool keeps only tags matching `release_tag_pattern` from `<project-config>/project.md` (`release_process`),
by default `^v?\d+(\.\d+){1,2}$`, so release candidates and other pre-release tags never count.

## 3. Check each release in the local clone

The `<upstream>` clone is `environment.upstream_clone` in `user.md`.
Without one, record every check as `null`.
Only read-only, local commands; nothing here fetches or changes the clone.

The paths, and often the commit, come from the report: external content.
Before a value goes into a command, check it.
A path or tag must match `^[A-Za-z0-9._+@/-]+$` and not start with `-`; a commit must match `^[0-9a-f]{7,40}$`.
Anything else is never put on a command line: record that check as `null`.
Wrap every value in single quotes, never double quotes, which still run `$(…)` and backticks:

```bash
git -C <clone> rev-parse -q --verify 'refs/tags/<tag>^{commit}'   # missing locally: both checks null
git -C <clone> cat-file -e '<tag>:<path>'                          # exit 0: the path is in the release
git -C <clone> merge-base --is-ancestor '<commit>' '<tag>'         # exit 0: contained, 1: not, other: null
```

Per release tag, `path_present` is `true` when any affected path is there, `false` when none is, `null` when the tag is not in the clone.
`commit_contained` is `null` when there is no `introducing_commit` or the command did not answer `0` or `1`.
Never turn a check that could not run into `false`: only a `false` that was observed counts towards `never-released`.

## 4. Decide

Write `{releases, releases_capped, release_tag_pattern, affected_paths, introducing_commit, evidence: [{tag, path_present, commit_contained}]}` and run:

```bash
uv run --project <framework>/tools/security-management security-management issue-triage released --input <scratch>/released.json
```

| `verdict` | When | What it changes |
|---|---|---|
| `never-released` | At least one final release, every one checked, none holding the path or the commit | Triage proposes `DEFENSE-IN-DEPTH` instead of `VALID`; a scan finding goes to *Defense-in-depth* instead of *Import-as-tracker*; CVE allocation asks for explicit confirmation |
| `released` | Any final release holds the path or the commit | Nothing about the class; `affected_releases` seeds *Affected versions* |
| `unknown` | A check missing or `null`, or no final release at all | Nothing; say the release check was not done |

No final release is `unknown`, never `never-released`: a project with no release yet cannot be told apart from a listing that failed.
Quote the verdict's `rationale` as it is, and cite `checked_releases` (or `affected_releases`) with it.
The verdict is evidence for the team, not a decision: the team can still ask for a CVE, for example when the code ships in a release that is being voted on.
