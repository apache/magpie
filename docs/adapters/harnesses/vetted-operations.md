<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Vetted operations for every harness](#vetted-operations-for-every-harness)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Vetted operations for every harness

Magpie skills use the [`vetted-ops` substrate](../../../tools/vetted-ops/)
as the default execution route for forge, tracker, workflow, and publication
actions in every harness. A harness may still use ordinary local commands for
inspection and tests, but it must not replace a vetted operation with a raw
`gh`, `curl`, `git push`, or similar command when a catalogue operation exists.

The route is selected by effect:

| Effect | Required route |
|---|---|
| Read-only forge or tracker data | `vetted-op-read` |
| Cloud configuration read | `vetted-op-cloud` under the current checkout’s approved policy, with confirmation by default |
| Adding or removing an ordinary upstream label | `vetted-op-label`, which refuses every guarded label (those go through `vetted-op`) |
| Confirmed tracker or workflow mutation | `vetted-op` |
| Confirmed repository publication or branch repair | `vetted-op-git` |
| Confirmed batch tracker mutation | `vetted-op-tracker-batch` or its unprompted variant only where the skill explicitly permits it |

If a needed action is refused because the catalogue has no fixed-shape
operation, or because the caller is missing a narrowly scoped grant, the
harness must stop rather than fall back to an unrestricted command. Report the
operation name, parameters, caller, and refusal reason; then add the smallest
reviewed catalogue or caller-policy entry needed for that workflow. New
operations must validate all parameters, derive destinations from approved
policy, and preserve the read/write confirmation boundary.

This rule applies equally to interactive, headless, CI, and server-side
harnesses. Native harness approval is an additional confirmation layer, not a
replacement for vetted operations.
