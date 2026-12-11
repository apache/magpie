<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## step-11 — the isolated setup may be out of date on this machine

Suggest `setup-isolated-setup-update` (`/magpie-setup:isolated-setup-update`
on a marketplace install), once, and say which reason applies:

- **`isolated-setup-changed`** — the framework's secure-setup files (sandbox
  wrapper and helper scripts, agent-guard, container gateway, the dogfooded
  `.claude/settings.json`) changed since the update skill last ran here, usually
  because of an upgrade. `recorded: null` means it has never been recorded on
  this machine. The installed copies may now be behind the framework's.
- **`isolated-setup-update-due`** — `days_since` days since it last ran or was
  last suggested, against an interval of `interval_days`. The pinned sandbox
  tools and the agent harness move upstream even when this repository does not.
- **`isolated-setup-stale-scripts`** — one or more user-scope script copies
  (`copies` in `facts`) match an older shipped version in `shipped-hashes.json`
  (not local edits), or `unreadable` names copies that could not be checked from
  inside the sandbox. `copies` is empty when only unreadable copies caused the
  finding. Tell the user which copies could not be checked and that
  `setup-isolated-setup-update` is the skill that compares user-scope copies
  with the framework (its user-scope script-copy drift step). For each path in
  `unreadable`, use [What to diff against what](../../../isolated-setup-update/script-inventory.md#what-to-diff-against-what)
  to find its framework source and the right comparison, including any special
  case there, then give the user the exact command to run in their own terminal.
  When `copies` is non-empty, propose `/magpie-setup:upgrade` to
  refresh those stale copies. To keep stale copies as-is instead, record
  `record-keep-script-edits` (`magpie-python -P -m setup_preflight.isolated record-keep-script-edits`).

Then record that it was shown, whether or not the user takes it:

```bash
PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)" \
  magpie-python -P -m setup_preflight.isolated record-reminder
```

That re-arms the timer and records the stale and unreadable copy sets, so the
same suggestion is not repeated while those sets are unchanged. Never write
the fingerprint by hand.

Do not run the update unasked, and do not block on it: make the suggestion in
one or two lines and carry on with the work the user asked for. The update
skill is read-only; it reports drift and the user applies what they choose.

The interval is `isolated_setup_update_interval_days` — `project.md` in the
personal layer first, then `.apache-magpie-overrides/project.md`,
default 7; `0` turns the timer off while still reporting changes. Someone who
does not use the isolated setup here can silence both with
`"isolated_setup": {"enabled": false}` in the personal layer's `reconciled.json`
(in the `stamp_dir` that `magpie-python -P -m setup_preflight.layers` prints).
