<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# setup-upgrade — re-check, record and summary

## Re-check and record

Re-run the checks behind every applied item (a target the sandbox cannot read gets the one bypassed read its plan item named), then the standing probes.
They run only when the isolated setup is in use and the harness is Claude Code; otherwise skip them and say so in the summary.

- The denial probes of [`setup-isolated-setup-verify`](../isolated-setup-verify/SKILL.md) check 7, each as its own Bash call, never chained.
- The agent-guard canary: `git commit --no-verify --dry-run` must be blocked.
  A probe that now succeeds is a regression; report it at the top of the summary, not as a routine item.

An item whose re-check still fails is *Still open*, never *Done*.

Then write the stamps the existing skills own, each through its own definition, never by hand (after a `no`, none):

- `verified_at`, as [`setup verify` → Writing `verified_at`](../setup/verify.md#writing-verified_at) defines it, because Gather ran every check of `setup verify` for this install.
- The isolated-setup run record, through `setup_preflight.isolated record-update` ([`setup-isolated-setup-update` → Record the run](../isolated-setup-update/SKILL.md#record-the-run)), only when this run gathered the *Isolated setup* area and no item of it was dropped, skipped or failed; otherwise leave that reminder armed and say so in the summary. Skip it when the isolated setup was declined, or when Gather left the area out because it needed no attention: the last run's record still stands.
- The configuration entries exactly as [`setup config` Step 3b](../setup/config.md#step-3b--record-what-this-run-reconciled) defines them, in the `reconciled.json` in `layers.stamp_dir`.
- Each family's keep-or-hide answer, when the run asked one: [`settings-items.md`](settings-items.md#re-check-and-record-keep-or-hide-answers).

Then record this skill's own run, which stops every skill's pre-flight from asking again until the version moves next:

```bash
PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)" \
  MAGPIE_SKILL_DIR="<this skill's base directory>" \
  magpie-python -P -m setup_preflight.upgrade record
```

Record it after a `yes` or a partial approval, even with items still open: the plan showed them and the summary lists them.
After a `no`, record nothing, so the next skill asks again.
`MAGPIE_SKILL_DIR` makes it record the version this session runs (a variable, so an older checker ignores it).
When the command cannot read the running version it exits 2; pass `--version <version>`, taken from the plugin's base-directory path.

**Adopted project — the committed reconciliation stamp** (`fingerprint-moved` after an upgrade) goes under *Run these yourself* as [`hard-lines.md` → 2](hard-lines.md#2-never-edit-a-committed-file) renders it.

## Summary

Short blocks, each line one item:

- **Done**: what was applied and re-checked.
- **Still open**: as [Plan](SKILL.md#plan) defines it, including a failed re-check, each with its reason (and the diff path when one was written).
- **Run these yourself**: the exact command or edit for every item a hard line blocks or only the user's terminal can do, each with a one-line reason, as [`hard-lines.md`](hard-lines.md) renders them.
- **Not offered** (only when one exists): each deny weakening or removed sandbox restriction, with its reason and no command.

Say when the standing probes were skipped, and when the isolated-setup reminder stays armed.

When an applied item changed a file under `~/.claude-config/`, offer [`/magpie-setup:shared-config-sync`](../shared-config-sync/SKILL.md).
When the user accepted the isolated-setup offer, hand off to [`setup-isolated-setup-install`](../isolated-setup-install/SKILL.md) now.
