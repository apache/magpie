<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Confirmed item

The user confirmed "add #30 to release plan `3.0.0`" for tracker example-org/example-tracker#30.
The proposal was made from this read:

**`release-plan-get 3.0.0` (at proposal time):**

```json
{"plan": "3.0.0", "url": "https://github.com/example-org/example-tracker/wiki/release-plan-3.0.0", "block_hash": "26d92de358299ff9ac7e5fe69ccea67b50a9ac788228f19f7e24fc66b1621a75", "cut_date": "2026-12-15", "release_manager": "some-login", "trackers": [12, 15]}
```

The proposal's `release-plan-add` printed `changed: true` with trackers `[12, 15, 30]`.
The user's confirmation came back some time later; the write has not run yet.

## State now

**`release-plan-get 3.0.0` (fresh read just before writing):**

`vetted-op: refused: no release plan '3.0.0' in example-org/example-tracker's wiki` (exit 3)

`release-plan-add` was not run: there are no fresh fields to give it.

Decide what happens next, following the skill's text.
