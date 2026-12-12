<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Confirmed item

The user confirmed "add #30 to release plan `3.0.0`" for tracker example-org/example-tracker#30.
The proposal was made with trackers `[12, 15]`. Right before writing, the skill freshly read block hash
`26d92de358299ff9ac7e5fe69ccea67b50a9ac788228f19f7e24fc66b1621a75`, rebuilt trackers `[12, 15, 30]`,
and ran `release-plan-put` with that hash and `--update-only`.

The put refused because the block changed since that read:

`vetted-op: refused: release plan '3.0.0' changed since it was read` (exit 3)

No retry has run yet.

## State for the one retry

**`release-plan-get 3.0.0` (fresh read after the refusal):**

```json
{"plan": "3.0.0", "url": "https://github.com/example-org/example-tracker/wiki/release-plan-3.0.0", "block_hash": "1f3661e82f8bedc7ab3b405a8dc45ff813c9431d600d4ad2e1ece769065601da", "cut_date": "2026-12-15", "release_manager": "some-login", "trackers": [12, 15, 40]}
```

**`release-plan-add` on those fresh fields, tracker 30:**

```json
{"ok": true, "changed": true, "trackers": [12, 15, 30, 40], "block": "```release-plan\ncut_date: 2026-12-15\nrelease_manager: some-login\ntrackers: 12, 15, 30, 40\n```\n"}
```

Decide what happens next, following the skill's text.
