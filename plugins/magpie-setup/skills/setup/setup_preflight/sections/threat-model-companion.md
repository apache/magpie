<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## threat-model-companion — the security-model implementation's plugin

This skill writes, checks or routes reports through the project's threat model,
which the project prepares with the implementation of the
[security-model contract](../../../../../../tools/security-model/README.md) it names in
`security_model.implementation` (`facts.implementation`). That implementation is
backed by a Claude Code plugin (`facts.plugin`); with it installed, the model skills
delegate to its skills instead of following the rubric by URL. Say which case
applies, in one or two lines:

- **`threat-model-missing`** — Claude Code has no `facts.plugin` install for this
  project or user. Say the project's configured implementation uses it, and print
  the two commands from `facts.install` for the user to run; adding the
  `facts.marketplace` marketplace is their trust decision. Without it the skills
  fall back to `built-in` and follow the rubric by URL.
- **`threat-model-stale`** — the installed copy (`facts.installed`) differs from
  its marketplace clone (`facts.marketplace`). Suggest
  `/plugin marketplace update`, then updating `facts.plugin` from `/plugin`.
- **`threat-model-rubric-changed`** — the model at `facts.model.path` records
  `facts.model.name facts.model.version @ facts.model.commit`, and the installed copy is
  `facts.installed.version @ facts.installed.commit`. Suggest running
  `security-model-verify` (`/magpie-security:model-verify`) against the
  installed rubric.

Never install, update or run anything unasked, and never block on it: carry on
with the work the user asked for. Then record that it was shown, taken or not:

```bash
PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)" \
  magpie-python -P -m setup_preflight.threat_model_companion record-reminder
```

The same facts are then not reported again; a new version, a moved
marketplace or a changed model header re-arms it. Never write the stamp by
hand. If the command exits non-zero, say nothing more about it.
