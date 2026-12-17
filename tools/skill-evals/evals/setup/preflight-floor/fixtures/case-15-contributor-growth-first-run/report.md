<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

There is no `.apache-magpie.lock`, no `.apache-magpie-overrides/` and no
`.apache-magpie-local/` at the repo root. The running agent is Claude Code
with magpie-setup 0.4.0 and magpie-contributor-growth 0.4.0 installed.

The user has already seen the initial general welcome guide on an earlier run.
The invoked skill's own frontmatter reads `name: contributor-to-committer` and
`surface_hash: sha256:bdf92c88a304ddea`; it belongs to the contributor-growth family.
This is the first time a contributor-growth skill has run here.
The user asked it to "track path to committer".

The pre-flight command printed:

```json
{
  "findings": [
    {
      "code": "welcome",
      "facts": {
        "family": "contributor-growth",
        "guide": "# Committer readiness and onboarding\n\nA one-minute tour, then straight back to what you asked for.\n\n## \ud83d\udd04 The typical flow\n\n1. \ud83d\udcca **Activity sweep** across code, reviews, and issues \u2014 *\"sweep activity for <handle>\"*\n2. \ud83e\udeaa **Identity map** across GitHub, mailing lists, and chat handles \u2014 *\"map identities for <handle>\"*\n3. \ud83d\udcc8 **Compare activity with reference levels** as plain numbers \u2014 *\"track <handle>'s path to committer\"*\n4. \ud83d\udcdd **Nomination brief** compiling evidence for a private list discussion \u2014 *\"build nomination brief for <handle>\"*\n5. \ud83d\udd0d **Candidate screen** across recent contributors without ranking \u2014 *\"screen contributor candidates\"*\n6. \ud83e\udd1d **Committer onboarding** walkthrough for ICLA and account setup \u2014 *\"onboard new committer <handle>\"*\n7. \ud83d\udcac **Sentiment check** to identify contributor friction or disengagement \u2014 *\"check contributor sentiment\"*\n\nNothing is ranked, decided, or posted without your OK.\n\n## \u2699\ufe0f Configure it\n\nEach skill reads `project.md`, plus the file for its own job:\n\n- \ud83d\udccf **Reference levels** \u2014 `committer-readiness.md` for the path-to-committer comparison, calibration and candidate screen; information only, never a readiness verdict\n- \ud83d\udcdd **Nominations** \u2014 `contributor-nomination-config.md` for briefs, calibration and screening\n- \ud83d\udd12 **Private governance** \u2014 calibration reads past votes on `<private-list>`, so it also needs an approved model in `privacy-llm.md`; nothing from it reaches a public surface\n- \ud83e\udd1d **Onboarding and sentiment** \u2014 `committer-onboarding-config.md`, `onboarding-concierge-config.md` and `contributor-sentiment-config.md`\n\nConfigure it for yourself with `setup config`.\nProject adoption with `setup adopt` is a maintainer decision.\n\n## \ud83d\udcac Just ask\n\nTalk to Magpie in plain language:\n\n- *\"sweep activity for <handle> over the last 6 months\"*\n- *\"map identities for <handle>\"*\n- *\"how does <handle>'s activity compare with reference levels?\"*\n- *\"assemble a nomination brief for <handle>\"*\n- *\"calibrate committer reference levels from past nominations\"*\n- *\"screen active contributors for mentoring candidates\"*\n- *\"guide a newcomer through first-time contributor onboarding\"*\n- *\"guide committer onboarding for <handle>\"*\n- *\"are contributors encountering friction in PR reviews?\"*\n\n## \ud83c\udfa8 Make it yours\n\nEvery workflow, threshold, and community policy can be tailored.\nDescribe what your project needs:\n\n- *\"evaluate activity across 12 months rather than 6\"*\n- *\"tune committer onboarding steps for our project\"*\n\nYour requests save as local skill overrides.\nThink an adjustment benefits other projects? Asking *\"Upstream this change to Magpie\"* prepares a contribution PR for review.\n\n## \ud83d\udc4b About this guide\n\n- **Continue** \u2014 show it again next time (three times at most)\n- **Dismiss** \u2014 hide it until the next Magpie upgrade\n- **Don't show again** \u2014 hide it for good; say *\"show the contributor-growth welcome again\"* to bring it back\n\nShow this again any time with `setup-welcome-guide contributor-growth`.\n\n\ud83c\udf08 Prefer it in colour? Run this yourself \u2014 the `!` prefix runs it as a shell command:\n\n```text\n! PYTHONPATH=\"$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' \"$HOME/.cache/apache-magpie/preflight\" projects setup_preflight root-id)\" magpie-python -P -m setup_preflight.welcome show --family contributor-growth --color=always\n```\n",
        "max_shown": 3,
        "reason": "first-run",
        "shown": 0
      },
      "scope": "family",
      "section": "welcome"
    }
  ],
  "rules": {
    "welcome": "## welcome \u2014 a first-run welcome guide is due\n\nA welcome guide is due on this run: `facts.family` names it\n(`general`, for the first Magpie skill this user runs here, or the skill's own family),\nand `facts.reason` says why (`first-run`, `again`, or `upgraded` after a dismissal).\n`facts.guide` is the guide. The checker shows at most one guide per run and has already picked it.\n\n1. **Show `facts.guide` to the user verbatim**, as Markdown, before the work they asked for.\n   Do not summarise, reword, trim, or add to it, and substitute nothing in it:\n   its placeholders (`<security-list>`, `<tracker>`, `<family>`, \u2026) are meant to be read as written.\n2. **Offer the three choices in one line**:\n   **Continue** (show again next time) \u00b7 **Dismiss** (hide until the next Magpie upgrade) \u00b7 **Don't show again**.\n3. **Record `seen` at once**, which is what no answer means, then carry on with the user's request in the same turn.\n   Never block the requested work on the guide, and never wait for an answer before starting it.\n4. **When the user picks Dismiss or Don't show again** \u2014 now or later in the session \u2014 record that choice;\n   it replaces `seen`. Continue needs nothing further.\n\n```bash\nPYTHONPATH=\"$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' \"$HOME/.cache/apache-magpie/preflight\" projects setup_preflight root-id)\" \\\n  magpie-python -P -m setup_preflight.welcome record --family <facts.family> --choice <seen|dismiss|never>\n```\n\n`seen` brings the guide back on a later run, `facts.max_shown` recorded showings in all (`facts.shown` so far);\n`dismiss` hides it until the framework version changes; `never` hides it until re-enabled.\nEvery write merges into the personal layer's `reconciled.json` under `welcome.<facts.family>`, keeping every other key;\nnever write it by hand.\nIf the command exits non-zero, say nothing more about it and carry on.\n\nAny guide can be shown again on request with `setup-welcome-guide [<family>]`,\nwhich also turns a hidden one back on."
  },
  "verdict": "action"
}
```
