<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Silencing the session-end offer

Companion to [`SKILL.md`](SKILL.md). Read it before offering this skill at the end of a session, or when the user asks to turn that offer off.

Each user can opt out of the proactive *"want me to upstream what we hit?"* prompt at session end.
Set, in the adopter repo's gitignored per-user `.apache-magpie-overrides/user.md`:

```yaml
contributions:
  suggest_upstream_fixes: false
```

When the key is `false` (or absent and the user has declined before), the skill is **not** offered at session end; it stays invocable on demand (`setup-upstream-fix`).
By default it is offered once when a session hit a framework defect, and a decline holds for the rest of that session.
