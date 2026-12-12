<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## threat-model-companion — the Alpha-Omega threat-model plugin

This skill writes, checks or routes reports through a threat model built on the
[Alpha-Omega threat-model rubric](https://github.com/alpha-omega-security/threat-model).
Its plugin is a strongly recommended companion of the security family: with it,
the model skills delegate to the maintained rubric skills instead of following
the rubric by URL. Say which case applies, in one or two lines:

- **`threat-model-missing`** — Claude Code has no `threat-model@threat-model`
  install for this project or user. Recommend installing it at user scope,
  and print the two commands from `facts.install` for the user to run; adding
  the `alpha-omega-security/threat-model` marketplace is their trust decision.
- **`threat-model-stale`** — the installed copy (`facts.installed`) differs from
  its marketplace clone (`facts.marketplace`). Suggest
  `/plugin marketplace update threat-model`, then updating the plugin from
  `/plugin`.
- **`threat-model-rubric-changed`** — the model at `facts.model.path` records
  rubric `facts.model.version @ facts.model.commit`, and the installed copy is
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
