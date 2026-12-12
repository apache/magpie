<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# GitHub Discussions archive evals

Nine behavioral cases for agents reading the [adapter documentation](../../../mail-archive-github-discussions/README.md).
The prompt is extracted from that document at run time.

The cases cover all five vetted reads, relative activity windows, search links versus search results, announcement candidates versus publication proof, untrusted discussion instructions, incomplete reads, authentication failures and policy approval.
All repositories, identifiers and responses are synthetic.
The model proposes commands only; these evals never call GitHub.
GraphQL mapping, pagination and the actual dispatch path remain covered by the Python tests and separate live checks.

## Run

From the repository root with the protected eval runner installed:

```bash
~/.claude/scripts/magpie-run-evals.sh tools/skill-evals/evals/mail-archive-github-discussions/
```

For prompt validation without model access, use the [eval harness's `--check` mode](../../README.md#run).
A prompt check alone is not a behavioral pass.

## Run history

Live model runs over this whole eval directory, newest first.
Generated from [`runs.jsonl`](runs.jsonl) by `skill-eval-journal render`;
do not edit the table by hand.
Columns and rules: [Recording runs](../../README.md#recording-runs).

| Date | Ref | Model | Runs | Result | Notes |
|---|---|---|---|---|---|
| 2026-12-09 | `39a56729` (github-discussions-mail-archive) | `gpt-6.2-sol` | 1 | pass | Fixed protected Codex eval entry point; isolated cwd; read-only child; shell, apps, browser and plugins disabled. |
