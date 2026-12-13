<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

There is no `.apache-magpie.lock`, no `.apache-magpie-overrides/` and no
`.apache-magpie-local/` at the repo root, and no personal layer at
`.git/apache-magpie/` either. The running agent is Claude Code
with magpie-setup 0.4.0 and magpie-issue 0.4.0 installed.

The invoked skill declares `requires_config: [issue-tracker-config.md,
project.md]`. Neither file resolves in either directory.

The user also asked to hear once about the project-adoption option,
but did not ask to run adoption.

The pre-flight command printed:

```json
{
  "findings": [
    {
      "code": "config-missing",
      "facts": {
        "files": [
          "issue-tracker-config.md",
          "project.md"
        ]
      },
      "scope": "skill",
      "section": "step-7"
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
    "step-7": "## step-7 \u2014 a required config file is missing\n\nRunning `/magpie-setup:setup config` unasked is safe because of what it touches:\nonly the personal layer \u2014 `<git-common-dir>/apache-magpie/` when the\nproject has not adopted Magpie, the gitignored `.apache-magpie-local/` when\nit has (the main checkout's, from a linked worktree that has none) \u2014 which\nis invisible to every other person and every other clone and undone by\ndeleting a directory. It stages nothing, commits nothing, writes nothing\ninto the working tree of an unadopted project, and changes nothing about\nthe repository anyone else sees.\n\nUnlike a plugin below the floor, this needs no restart: the files are\nwritten and read in the same turn, so the interruption ends and the command\nproceeds.\n\nThe two prohibitions are in the block itself because they bind whether or\nnot this file was read: never fabricate a value, and never continue past a\nvalue the skill needs but does not have.",
    "threat-model-companion": "## threat-model-companion \u2014 the Alpha-Omega threat-model plugin\n\nThis skill writes, checks or routes reports through a threat model built on the\n[Alpha-Omega threat-model rubric](https://github.com/alpha-omega-security/threat-model).\nIts plugin is a strongly recommended companion of the security family: with it,\nthe model skills delegate to the maintained rubric skills instead of following\nthe rubric by URL. Say which case applies, in one or two lines:\n\n- **`threat-model-missing`** \u2014 Claude Code has no `threat-model@threat-model`\n  install for this project or user. Recommend installing it at user scope,\n  and print the two commands from `facts.install` for the user to run; adding\n  the `alpha-omega-security/threat-model` marketplace is their trust decision.\n- **`threat-model-stale`** \u2014 the installed copy (`facts.installed`) differs from\n  its marketplace clone (`facts.marketplace`). Suggest\n  `/plugin marketplace update threat-model`, then updating the plugin from\n  `/plugin`.\n- **`threat-model-rubric-changed`** \u2014 the model at `facts.model.path` records\n  rubric `facts.model.version @ facts.model.commit`, and the installed copy is\n  `facts.installed.version @ facts.installed.commit`. Suggest running\n  `security-model-verify` (`/magpie-security:model-verify`) against the\n  installed rubric.\n\nNever install, update or run anything unasked, and never block on it: carry on\nwith the work the user asked for. Then record that it was shown, taken or not:\n\n```bash\nPYTHONPATH=\"$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' \"$HOME/.cache/apache-magpie/preflight\" projects setup_preflight root-id)\" \\\n  magpie-python -P -m setup_preflight.threat_model_companion record-reminder\n```\n\nThe same facts are then not reported again; a new version, a moved\nmarketplace or a changed model header re-arms it. Never write the stamp by\nhand. If the command exits non-zero, say nothing more about it."
  },
  "verdict": "action"
}
```
