<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# The closing model-update offer

Companion to [`SKILL.md`](SKILL.md#step-6--recap) and [`bulk-mode.md`](bulk-mode.md).
Read it before building the recap of a run that applied or recorded a disposition, or when the user asks to turn the offer off.

A run that applied or recorded a disposition (VALID, DEFENSE-IN-DEPTH, INVALID, INFO-ONLY or duplicate) ends by offering [`security-model-update`](../model-update/SKILL.md)
over the decisions made since the model's last revision date, which is that skill's default window.
It is an offer only: nothing runs unless the user asks for it.

Pass the run's decisions as `decisions`, one `{issue, disposition, announced}` per tracker (`issue_url` too on a non-GitHub backend),
where `announced` is true once the tracker carries the `announced` label.
`<sm> render-recap` adds the offer to a single-tracker recap; in bulk mode `<sm> model-update-offer` (`{tracker, decisions, declined, user}`) prints it for the end of the recap.
A VALID decision is never proposed as a model entry: `security-model-update` uses it in its regression check,
and only once its announcement is published, so one whose tracker is not announced yet is listed as waiting.

The offer is withheld:

- when the user declined it earlier in the same session: pass `declined: true`, so a decline holds for the rest of the session;
- when the user turned it off: pass the `security_issue_sync` block of the resolved `user.md` ([order](../../../../AGENTS.md#usermd-resolution-order)) as `user`.

```yaml
security_issue_sync:
  suggest_model_update: false
```

With the key `false`, the skill is still invocable on demand (`security-model-update`); only the closing offer stops.
