<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [repo-hardening](#repo-hardening)
  - [Prerequisites](#prerequisites)
  - [The catalogue](#the-catalogue)
  - [The validator](#the-validator)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# repo-hardening

**Capability:** substrate:analytics

**Harness:** agnostic

The repository-hardening catalogue as data, and the validator that keeps it consistent.
The catalogue holds one entry per measure of the
[repository hardening design](../../docs/designs/2026-12-12-repo-hardening.md#catalogue),
and the `repo-hardening-audit` and `repo-hardening-apply` skills of the repo-health family read it.

## Prerequisites

- **Runtime:** Python 3.14+ run via `uv`; standard library only (the catalogue is TOML, read with `tomllib`).
- **CLIs:** None beyond the runtime.
- **Credentials / auth:** None.
- **Network:** Runs fully offline on the local catalogue file.

## The catalogue

[`src/repo_hardening/catalogue.toml`](src/repo_hardening/catalogue.toml) has one `[[measure]]` table per measure.
It is TOML rather than YAML so that the package stays on the standard library.

| Field | Meaning |
|---|---|
| `id` | `H-<CATEGORY>-<NN>`, stable and never reused |
| `category` | The ID prefix: `BR`, `WF`, `SC`, `CL`, `DP`, `RL`, `CC`, `MN` or `ASF` |
| `title` | What the measure does, in one line |
| `check_kind` | List of `R` (repository files), `A` (GitHub API), `E` (external system) |
| `needs_admin` | `true` when the check reads a setting that only an admin can read |
| `applies_to` | `all`, or `asf` for the `H-ASF-*` measures |
| `default_priority` | `high`, `medium` or `low` |
| `detect` | What the check reads |
| `zizmor_audits` | zizmor audits that cover the measure |
| `routes` | `asf`, `self-admin` and `delegated`: how the change is made under each management model |
| `origin` | Where the measure comes from |

An `asf` measure has only the `asf` route.
A measure that applies to all repositories names no ASF-only system outside `routes.asf`.

## The validator

```bash
uv run --project tools/repo-hardening repo-hardening-catalogue-validate
uv run --project tools/repo-hardening repo-hardening-catalogue-validate path/to/catalogue.toml --pages-dir path/to/checks
```

It refuses:

- duplicate IDs, and IDs that do not match `^H-(BR|WF|SC|CL|DP|RL|CC|MN|ASF)-\d{2}$`;
- a `category` that differs from the ID prefix;
- missing or unknown fields, and fields of the wrong type;
- `check_kind`, `applies_to` or `default_priority` values outside the lists above;
- zizmor audit names that are not in the allowlist kept in the validator (`ZIZMOR_AUDITS`);
- `applies_to = "asf"` on an ID other than `H-ASF-*`, and the reverse;
- missing routes;
- ASF wording (`.asf.yaml`, INFRA, ATR, Boxer, Apache, ASF, `apache.org`, `commits@`, `private@`) in an `applies_to = "all"` measure outside `routes.asf`.

With `--pages-dir DIR` it also requires a page `DIR/<ID>.md` for every measure; the check is off by default.

The same checks are importable: `repo_hardening.validate(path, pages_dir=None)` returns the list of problems, empty when the catalogue is valid, and `repo_hardening.measures()` returns the entries.

The `repo-hardening-catalogue` prek hook runs the validator on every change to this tool, and the tests under `tests/` run in the workspace test suite.
