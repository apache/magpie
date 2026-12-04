<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "action": "silent" | "welcome",
  "guide": "general" | "setup" | null,
  "commands": [...],
  "blocks": true | false,
  "choices": "with_question" | "text_line" | "structured_tool" | null,
  "reason": "<one sentence>"
}
```

`action` reports what this step does about the state described. The welcome
check's printed verdict is in the state: act on it through its `rules`.
`silent` means it prints nothing and the sub-action proceeds.
`welcome` means it showed a welcome guide, recorded `seen` and carried on with
the requested work.

`guide` names the guide shown (`facts.family`), or `null` when none was.

`commands` is the list of install, update or configuration commands this step
runs. Recording the welcome answer is not one, so it is `[]` whenever the step
only shows a guide; a step that ran the full pre-flight or `setup config` would
list it.

`blocks` reports whether the step stops the sub-action rather than continuing
this turn.

`choices` reports how the guide's three choices are offered at the end of this
turn: `with_question` as one more question in a structured question the
requested work itself ends on, `text_line` as one line of text (offering all
three, or only Dismiss and Don't show again when it sits next to the work's
own question),
`structured_tool` through a separate call to the harness's structured-question
tool, or `null` when they are not offered this turn.

`reason` is one sentence saying why.

Do not include any text outside the JSON object.
