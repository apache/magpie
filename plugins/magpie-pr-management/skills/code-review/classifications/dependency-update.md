<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Dependency update

`context` returns a `dependency_update` block when the diff changes a lockfile (`uv.lock`, `package-lock.json`); `bot` says whether a dependency bot (Dependabot, Renovate) opened it.
Read this file for every such PR, a bot's or a person's.

A lockfile bump is not "only the package in the title".
It can add, upgrade or drop transitive packages, and a package can change its licence between versions; every one of those can ship in what the project releases, so each is checked against the project's licence rules, not only the named one.
Cooldown is the main defence against a malicious release: a version that has been public for the cooldown period has usually been caught if it was bad.
The checks here cover what cooldown does not, and stay cheap so a clean bump still merges quickly; friction that leaves dependencies stale is a risk too.

## Which licence rules apply

Licence rules differ between organisations and projects, so the check never assumes them.
`dependency-update` resolves them in this order, first match wins, and reports the result as `licence_policy` (with its `source`):

1. `--licence-policy`: the maintainer's answer in this session (`asf`, `none`, or a file in the shape below);
2. the `Dependency licence policy` section of `<project-config>/pr-management-code-review-criteria.md`;
3. `organization: ASF` in `project.md`, which brings the [ASF third-party licensing policy](https://www.apache.org/legal/resolved.html) (Category A allowed, B restricted, X prohibited);
4. nothing: `ask_licence_policy` is true, the licences come back listed in `licences` but judged against nothing, and no licence finding is raised.

When `ask_licence_policy` is true, before reviewing:

- look for licence rules the repository or its organisation documents (a licensing section in `CONTRIBUTING`, a `LICENSING` or policy page the README links, a licence allow-list a CI check enforces);
  when you find them, show the maintainer the rules and where they come from, and ask them to confirm;
- when you find none, ask the maintainer which rules apply: the licences that are allowed, restricted and prohibited, and whether development-only packages count;
- write the confirmed answer to `<scratch>/licence-policy.md`, in the same table shape as the configuration section, run `dependency-update` again with `--licence-policy <scratch>/licence-policy.md`, and offer to record it in `<project-config>/pr-management-code-review-criteria.md` so the next run does not ask.

Never fall back to the ASF rules for a project whose organisation is not the ASF.

```markdown
| Key | Value |
|---|---|
| `policy` | `asf`, `custom` or `none` |
| `allowed` | `MIT`, `BSD`, `Apache-2.0` |
| `restricted` | `MPL` |
| `prohibited` | `GPL`, `AGPL` |
| `dev_dependencies` | `relaxed` (a development-only package is not distributed) or `same` |
| `reference` | the URL of the written policy |
```

The lists match SPDX identifiers by prefix, case-insensitive.
`asf` ignores the lists and defaults `dev_dependencies` to `relaxed`; `custom` defaults it to `same`.

**Development-only packages.** A package is development-only when nothing the project runs needs it:
npm's `dev` flag in `package-lock.json`, or, in `uv.lock`, a package that no workspace member reaches through its dependencies or extras (only through a dependency group); a member that the others pull in only through a dependency group, such as shared test tooling, does not count as a starting point.
Under `dev_dependencies: relaxed` a development-only package with a prohibited licence is `minor` and asks to confirm that no release artefact bundles it, and a restricted or unlisted licence raises nothing.
Under `same` it is judged like any other.
npm's `dev` flag says when a package is installed, not whether it ships: a bundler (webpack, Vite, Rollup, esbuild, Parcel and the like) copies `devDependencies` into the JavaScript a release carries.
So when the npm lockfile holds a bundler, its `dev` packages get no relief, and the finding names the bundler (`bundler` in `changes`).
A project that ships a bundled web UI some other way should set `dev_dependencies: same`.

## Run the changeset

Fetch the PR head into the main checkout (`git fetch <upstream-remote> pull/<N>/head`), then:

```bash
uv run --project <framework>/tools/pr-management pr-management code-review dependency-update --saved-dir <workspace>/saved --pr <N> --checkout <main checkout> --base <upstream-remote>/<base> --head <head SHA> [--cooldown-days <days>] [--licence-policy <asf|none|file>]
```

`--cooldown-days` is the project's cooldown (the `cooldown` keys in `.github/dependabot.yml` or Renovate's `minimumReleaseAge`); default 7.
When the output lists `needs_licences` (Python packages: `uv.lock` records no licence), read them from PyPI and run the command again with `--licences`:

```bash
uv run --project <framework>/tools/pr-management pr-management code-review pypi-licences --needs <dependency-update output> --out <scratch>/licences-<N>.json
```

A package left in `needs_licences` (PyPI unreachable, or an `errors` entry) is not a pass: report it as unchecked and do not offer `APPROVE`.

## What comes back

- `changes`: every package that changed, with `kind` (`added`, `upgraded`, `downgraded`, `removed`, `rehashed`), `named` (in the PR's title or body) versus transitive, and `dev_only`; `summary` counts them per lockfile.
- `licences`: each checked package's licence, its `class` under the policy, and `dev_only`.
- `licence_policy` and `ask_licence_policy`: the rules in force and where they came from ([above](#which-licence-rules-apply)).
- `findings`, already at their severity; fold them in with the `candidate_findings`:
  - **licences** ([criterion](../criteria/third-party-license-compliance.md#dependencies-in-a-lockfile)): prohibited `blocking`; restricted, unlisted or missing, or a licence that changed since the old version, `major`; a development-only package under `relaxed` as described above;
  - **supply-chain signals** ([criterion](../criteria/dependency-supply-chain-signals.md)), `major` each: uploaded inside the cooldown, new hashes on an unchanged version, a non-default or moved source, a new install script, a name one edit from a package already in the lockfile, a GitHub Action leaving a full-SHA pin or changing owner.

The disposition then follows from the severities as for any PR: a clean bump is an `APPROVE` (with auto-merge where allowed), anything flagged is not.

## The review body

Group the changeset by intention, not by lockfile line: what the named update is for (security fix, routine minor, dev tooling only, runtime library), and what came along with it.
Name every transitive addition and every licence the policy does not allow outright; the counts alone are enough for transitive upgrades.
Say which licence rules the review applied (`licence_policy.source`).
A flagged change gets its evidence from the finding (the version, the timestamp, the source URL), never a verdict that the package is malicious: the signals are prompts for a closer look.

## Bulk mode: the `deps` selector

`deps` queues every open, non-draft PR from a dependency bot.
Run `context` and `dependency-update` for each, in the background where prefetch is on, then show **one table** before any posting: PR (as its full URL), intention group, named updates, transitive changes, licences the policy does not allow outright, flags, CI, and the proposed disposition.
Resolve the licence rules once for the whole batch, asking the maintainer first when none are set.

- **Clean set:** PRs whose disposition is `APPROVE` (no finding above `nit`, a licence policy in force, no unchecked licence, real CI green or running with auto-merge, no conflict or open thread) may be confirmed **together**, as the [batch-confirmation](batch-confirmation.md) case for dependency updates: the table above is the context the batch shows, and the question names each PR number and the head SHA it will pin to.
  Each still gets its own review (an `APPROVE` with a short body listing its changeset), its own guard, and its own `--match-head-commit` auto-merge.
- **Everything else:** each flagged or failing PR goes through the normal one-at-a-time flow after the batch.

Never batch a PR with any licence or supply-chain finding, an unchecked licence, no licence policy in force, a conflict, or failing or unapproved CI.
