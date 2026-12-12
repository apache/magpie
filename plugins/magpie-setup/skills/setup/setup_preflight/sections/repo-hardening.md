<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## repo-hardening — the repository hardening audit is due

**`code: "repo-hardening-due"`** — the project has a `repo_health.hardening` block in `repo-health-config.md`, and `facts.reason` says why the audit is due:

- **`never-checked`** — the audit has never run here and was never suggested.
- **`interval-elapsed`** — `facts.interval_days` days have passed since the last audit or the last suggestion, whichever is later.
- **`inputs-changed`** — a file the audit reads changed since then: `.asf.yaml`, `.github/workflows/`, `.github/actions/`, `.github/dependabot.yml`, `CODEOWNERS` or `SECURITY.md`.
- **`state-unreadable`** — `repo-health-state.json` exists but cannot be used (`facts.error`).
  Tell the user which file and why; leave it for them to inspect or remove, and do not record anything.

Once the work the user asked for is done, suggest `repo-hardening-audit` in one line, with the GAP count of the last audit (`facts.gap_count`, `null` when it never ran):

> The repository hardening audit is due (<reason>; last audit: <gap_count> GAPs). Run `repo-hardening-audit` when convenient.

Do not run the audit unasked and do not wait for an answer: it makes API calls, and the user decides when.

Then record that it was shown, whether or not the user takes it, unless the reason is `state-unreadable`:

```bash
PYTHONPATH="$(magpie-python -I -c 'import hashlib,os,sys;h,d,m,i=sys.argv[1:];r=os.path.realpath(os.curdir);s=os.stat(r);p=os.path.join(h,d,hashlib.sha256(r.encode()).hexdigest()[:16]);f=os.path.join(p,i);print(p if os.path.isdir(os.path.join(p,m)) and os.path.isfile(f) and open(f).read().split()==[str(s.st_dev),str(s.st_ino)] else h)' "$HOME/.cache/apache-magpie/preflight" projects setup_preflight root-id)" \
  magpie-python -P -m setup_preflight.repo_hardening record-suggestion
```

That writes `last_suggested_at` and the current inputs fingerprint, which restarts the timer and keeps a change already suggested from being suggested again.

`check_interval_days` in the committed `.apache-magpie-overrides/repo-health-config.md` sets the interval, default 28; `0` turns the timed suggestion off while a change of the inputs is still suggested.
