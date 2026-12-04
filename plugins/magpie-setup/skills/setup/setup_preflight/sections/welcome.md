<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## welcome — a first-run welcome guide is due

A welcome guide is due on this run: `facts.family` names it
(`general`, for the first Magpie skill this user runs here, or the skill's own family),
and `facts.reason` says why (`first-run`, `again`, or `upgraded` after a dismissal).
`facts.guide` is the guide. The checker shows at most one guide per run and has already picked it.

1. **Show `facts.guide` to the user verbatim**, as Markdown, before the work they asked for.
   Do not summarise, reword, trim, or add to it, and substitute nothing in it:
   its placeholders (`<security-list>`, `<tracker>`, `<family>`, …) are meant to be read as written.
2. **Record `seen` at once**, which is what no answer means, then carry on with the user's request in the same turn.
   Never block the requested work on the guide, and never wait for an answer before starting it.
3. **Offer the three choices at the end of the turn that showed the guide**, after that turn's work,
   unless the user has already picked one:
   **Continue** (show again next time) · **Dismiss** (hide until the next Magpie upgrade) · **Don't show again**.
   Ask them in that turn only, even when the requested work runs over more turns; never carry them to a later turn.
   - If the turn ends on a structured question from the requested work and that call has room for one more question,
     add the choices to it as one more question.
   - If the turn ends on the work's own question with no room for the choices in it —
     a typed answer it waits for (a confirmation, a draft to approve),
     or a structured question already holding as many questions as the tool takes (four for `AskUserQuestion`) —
     put one line of text just before that question, never a separate structured-question call,
     so the work's question stays the last thing the user answers.
     Start the line with *Welcome guide:* and offer only **Dismiss** and **Don't show again** in it,
     since no answer already means Continue and a bare *continue* could read as an answer to the work.
   - Otherwise, when the harness has a structured-question tool that lets the user pick from options
     (for example `AskUserQuestion`), ask with it, single-select, one option per choice, **Continue** first;
     without one, offer them in one line of text.
4. **When the user picks Dismiss or Don't show again** — now or later in the session — record that choice;
   it replaces `seen`. Continue needs nothing further.

```bash
PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)" \
  magpie-python -P -m setup_preflight.welcome record --family <facts.family> --choice <seen|dismiss|never>
```

`seen` brings the guide back on a later run, `facts.max_shown` recorded showings in all (`facts.shown` so far);
`dismiss` hides it until the framework version changes; `never` hides it until re-enabled.
Every write merges into the personal layer's `reconciled.json` under `welcome.<facts.family>`, keeping every other key;
never write it by hand.
If the command exits non-zero, say nothing more about it and carry on.

Any guide can be shown again on request with `/magpie-setup:welcome-guide [<family>]`,
which also turns a hidden one back on.
