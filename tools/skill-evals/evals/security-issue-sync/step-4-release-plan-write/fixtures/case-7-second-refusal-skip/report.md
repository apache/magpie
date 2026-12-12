<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Confirmed item

The user confirmed "add #30 to release plan `3.0.0`" for tracker example-org/example-tracker#30.
The proposal was made with trackers `[12, 15]`. Right before writing, the skill freshly read block hash
`26d92de358299ff9ac7e5fe69ccea67b50a9ac788228f19f7e24fc66b1621a75`, rebuilt trackers `[12, 15, 30]`,
and ran `release-plan-put` with that hash and `--update-only`.

The first put's push was rejected as non-fast-forward. The skill then performed its one allowed retry: it freshly
read block hash `1f3661e82f8bedc7ab3b405a8dc45ff813c9431d600d4ad2e1ece769065601da`, rebuilt trackers
`[12, 15, 30, 40]`, and retried with that fresh hash and `--update-only`.

The retry also refused:

`vetted-op: refused: release plan '3.0.0' changed since it was read` (exit 3)

Decide what happens next, following the skill's text.
