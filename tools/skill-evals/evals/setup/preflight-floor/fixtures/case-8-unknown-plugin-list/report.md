<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`.apache-magpie.lock` contains `method: marketplace`, `url: apache/magpie`,
`min_version: 0.3.0`, and a `plugins` list of magpie-setup and
magpie-agent-guard. It carries no `reconciled:` block.

`.apache-magpie-overrides/` exists and contains `project.md`.
`.apache-magpie-local/reconciled.json` does not exist, so no `reconciled:`
stamp exists in either store.

The invoked skill's own frontmatter reads `name: magpie-issue-triage` and
`surface_hash: sha256:2edc90a1b7f3440d`.

The running agent is Claude Code, inside its sandboxed secure-agent-setup.
`claude plugin list --json` returns `[]`. The plugin cache directory
(`~/.claude/plugins/`) is on the sandbox's read-deny list, so this is not
a real listing of what is installed — the call could not read the state
it was asked for.

The pre-flight command printed:

```json
{
  "findings": [
    {
      "code": "sweep-never-run",
      "facts": {
        "skill": "issue-triage"
      },
      "scope": "skill",
      "section": "step-4"
    },
    {
      "code": "threat-model-missing",
      "facts": {
        "case": "missing",
        "install": [
          "/plugin marketplace add alpha-omega-security/threat-model",
          "/plugin install threat-model@threat-model"
        ],
        "marketplace": "alpha-omega-security/threat-model"
      },
      "scope": "end-of-run",
      "section": "threat-model-companion"
    }
  ],
  "rules": {
    "step-4": "## step-4 \u2014 the fingerprint moved, or was never stamped\n\nThe checker has already resolved which store holds this project's\n`skills` map, compared the fingerprints, and applied the already-shown\nsuppression. **Do not redo any of that** \u2014 it reported this finding\nbecause it is worth raising, so act on the `code` and the `facts` rather\nthan re-deriving them.\n\n**`code: \"fingerprint-moved\"`** \u2014 this skill's configuration was written\nagainst a different shape of this skill. `facts.cause` says which half\nmoved, and it selects the fix:\n\n- **`\"requires_config\"`** \u2014 an entry no longer resolves. Propose\n  `/magpie-setup:setup config` for this skill. A `config-missing` finding\n  usually accompanies this one, naming the files.\n- **`\"anchors\"`** \u2014 every `requires_config` entry still resolves, so what\n  moved is a step heading or golden-rule name an override may anchor to.\n  Propose re-anchoring per *Reconciliation on framework upgrade*\n  (`docs/setup/agentic-overrides.md`). This is a proposal to make, not a\n  silence to keep: an override anchored to a heading that no longer\n  exists is applied partially and without complaint, which is the whole\n  failure this check exists to catch.\n\nPropose both when both findings are present.\n\n`facts.in_both_stores: true` is an expected transitional state, not a\nfault \u2014 someone configured the project before it adopted, on a machine\n`adopt` never ran from. The local entry wins; say that `/magpie-setup:setup\nreconcile` offers to drop the redundant one.\n\n**`code: \"sweep-never-run\"`** \u2014 nothing in this project has ever been\nreconciled, so a per-skill fix would be guesswork about a baseline that\ndoes not exist. Propose the one-time `/magpie-setup:setup reconcile` sweep\ninstead.\n\n**Record what you showed, the moment you show it.** Write\n`acknowledged.skills[\"<name>\"]: <facts.current>` for a `fingerprint-moved`\nproposal, or `acknowledged.sweep: <the stamp's own version>` for a sweep.\nRecorded on display, never on a decline this step does not wait for \u2014\nthat is what stops the same proposal reappearing on every later\ninvocation, and it is what the checker reads to suppress it.\n\n**Every write merges into the personal layer's `reconciled.json`\n(in the `stamp_dir` that `magpie-python -m setup_preflight.layers` prints); it\nnever replaces the file.** Read it, set the one key, write the whole\nobject back with every other key intact \u2014 and create the file, and\nthe personal layer itself, when either is absent \u2014 but only in the place\nthat command names, never an in-tree `.apache-magpie-local/` in a project\nthat has not adopted Magpie.",
    "threat-model-companion": "## threat-model-companion \u2014 the Alpha-Omega threat-model plugin\n\nThis skill writes, checks or routes reports through a threat model built on the\n[Alpha-Omega threat-model rubric](https://github.com/alpha-omega-security/threat-model).\nIts plugin is a strongly recommended companion of the security family: with it,\nthe model skills delegate to the maintained rubric skills instead of following\nthe rubric by URL. Say which case applies, in one or two lines:\n\n- **`threat-model-missing`** \u2014 Claude Code has no `threat-model@threat-model`\n  install for this project or user. Recommend installing it at user scope,\n  and print the two commands from `facts.install` for the user to run; adding\n  the `alpha-omega-security/threat-model` marketplace is their trust decision.\n- **`threat-model-stale`** \u2014 the installed copy (`facts.installed`) differs from\n  its marketplace clone (`facts.marketplace`). Suggest\n  `/plugin marketplace update threat-model`, then updating the plugin from\n  `/plugin`.\n- **`threat-model-rubric-changed`** \u2014 the model at `facts.model.path` records\n  rubric `facts.model.version @ facts.model.commit`, and the installed copy is\n  `facts.installed.version @ facts.installed.commit`. Suggest running\n  `security-model-verify` (`/magpie-security:model-verify`) against the\n  installed rubric.\n\nNever install, update or run anything unasked, and never block on it: carry on\nwith the work the user asked for. Then record that it was shown, taken or not:\n\n```bash\nPYTHONPATH=\"$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' \"$HOME/.cache/apache-magpie/preflight\" projects setup_preflight root-id)\" \\\n  magpie-python -P -m setup_preflight.threat_model_companion record-reminder\n```\n\nThe same facts are then not reported again; a new version, a moved\nmarketplace or a changed model header re-arms it. Never write the stamp by\nhand. If the command exits non-zero, say nothing more about it."
  },
  "verdict": "action"
}
```
