<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-pr — scope outcomes beyond a single match

From Step 2, when `scope` prints more than one `sub_packages` entry, a non-empty `overlapping` or `unmatched`, or a `detection` other than `matched`.

**Multiple sub-packages within one scope.** Not mixed: one tracker, with `sub_packages` and `packages` listing each,
and the *Affected versions* field carries **one line per sub-package**; propose each in Step 5.
A file two scopes' regexes both match is in `overlapping` and blocks too (no precedence exists).
Paths no label matched are in `unmatched`; `detection: unresolved` (no scope matched) asks the user.
`detection: disabled` is not unresolved: `scope` is the default label, or null when the project has none, and Step 5c applies no scope label.
