<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [`repo-health-config`](#repo-health-config)
  - [Prerequisites](#prerequisites)
  - [How to use](#how-to-use)
  - [Layers](#layers)
  - [What it reads](#what-it-reads)
  - [Tests](#tests)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# `repo-health-config`

**Capability:** substrate:setup

**Harness:** agnostic

Loads the `repo_health.hardening` block of `repo-health-config.md`, applies its defaults, checks every key, and layers the personal copy over the committed one, printing JSON.
The schema is documented in the template, [`plugins/magpie-setup/templates/repo-health-config.md`](https://github.com/apache/magpie/blob/main/plugins/magpie-setup/templates/repo-health-config.md); the design is [`docs/designs/2026-12-12-repo-hardening.md`](https://github.com/apache/magpie/blob/main/docs/designs/2026-12-12-repo-hardening.md).

## Prerequisites

- **Runtime:** Python 3.14+, stdlib only; run via `uv run --project <framework>/tools/repo-health-config`.
- **CLIs:** None beyond the runtime.
- **Credentials / auth:** None.
- **Network:** None; reads local markdown files only.

## How to use

Run it from the adopter repository root, or pass `--project-root`:

```bash
uv run --project <framework>/tools/repo-health-config repo-health-config hardening
```

```json
{
  "ok": true,
  "errors": [],
  "warnings": [],
  "sources": {"committed": ".apache-magpie-overrides/repo-health-config.md", "personal": null},
  "config": {
    "management_model": "self-admin",
    "admin_contact": null,
    "check_interval_days": 28,
    "share_state": false,
    "opt_out": {"H-BR-08": {"reason": "web-UI merges are common", "until": "2027-06-30", "personal": false}},
    "opt_out_categories": [],
    "priority_overrides": {},
    "project_type": "active",
    "target_level": null,
    "review_policy": null,
    "cloud": {"iac": null, "aws": null, "gcp": null, "azure": null}
  },
  "today": "2026-12-12",
  "expired_opt_outs": []
}
```

- `--today YYYY-MM-DD` sets the date opt-out expiry is judged on; the default is today in UTC.
  An opt-out holds through its `until` day and is listed in `expired_opt_outs` from the day after.
- `--file <path>` checks one file as the committed copy, with no personal layer; use it on the template or a draft.
- `--vetted-ops-policy <path>` names the vetted-ops policy the `cloud` block is compared with (default: `.apache-magpie-overrides/tools/vetted-ops/config.toml` under the project root), read only; each difference is a `warnings` line.
  Accounts, projects, subscriptions, the SSO profile, the impersonated account and the tenant must match.
  Storage targets and Key Vaults are a subset check: a configured one the policy lacks is a warning, while the policy may list more, such as the trail's log bucket, which belongs in the policy only.
- The exit code is 0 for a valid config, 1 when `errors` is not empty, and 2 for a usage error.

Each error names the file and the full key, for example `.apache-magpie-overrides/repo-health-config.md: repo_health.hardening.opt_out.H-BR-08.reason: a reason is required: …`.
A key with an invalid value keeps its default in `config`, so callers that must not go on with a broken config check `ok`.

From Python, `repo_health_config.hardening.load(project_root)` returns the same result as a `Loaded` object, and `Loaded.config.expired_opt_outs(today)` lists the expired opt-outs.

## Layers

- The committed copy is `.apache-magpie-overrides/repo-health-config.md`: an opt-out there is a reviewed project decision.
- The personal copy is `repo-health-config.md` in the first personal layer that has one, resolved as every other Magpie config file is (`layers.py`, a copy of `setup_preflight/layers.py`): `.apache-magpie-local/` in an adopted repository, `<git-common-dir>/apache-magpie/` otherwise.
- The personal copy may only add opt-outs and category opt-outs, which are marked `"personal": true`.
  A `confirm` entry it adds is kept, marked `"personal": true`, only so the audit reports it as ignored: a confirmation counts only from the committed copy.
  It cannot remove a committed opt-out, and any other key it sets to a different value is ignored with a warning.
  A personal copy with errors adds nothing.

## What it reads

Only the first fenced `yaml` block that holds `repo_health:` → `hardening:`, and only that branch of it, so a problem in another family's settings never affects this one.
The block is read with a stdlib YAML subset (`yamlish.py`): block mappings and sequences, flow lists and mappings, quoted strings, comments, booleans, `null` and integers.
Anchors, tags, block scalars and mappings inside a `- ` item are refused with the line number.

## Tests

```bash
uv run --project tools/repo-health-config --group dev pytest
```
