<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Matrix chat adapter evals

Eight behavioral cases for agents reading the [adapter documentation](../../../chat-matrix/README.md).
The prompt is extracted from that document at run time.

The cases cover the three contract verbs, an unconfirmed identity, a result cut short at `--max-pages`, a refused private room, instructions inside a message and a room topic, an authentication failure and the token file inside the sandbox.
All rooms, accounts and messages are synthetic.
The model proposes commands only; these evals never call a homeserver.
Room filtering, pagination and error handling remain covered by the Python tests and by separate live checks against real homeservers.

## Run

From the repository root with the protected eval runner installed:

```bash
~/.claude/scripts/magpie-run-evals.sh tools/skill-evals/evals/chat-matrix/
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
| 2026-12-28 | `d05d491c` (feat-chat-matrix) | `claude-sonnet-5-5` | 1 | pass | First run of the new suite, on the uncommitted adapter branch. |
