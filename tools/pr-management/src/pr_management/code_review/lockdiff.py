# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
"""A dependency update's full changeset, its licences, and cheap supply-chain flags.

A bot's dependency PR names one package, or a group, in its title, but the
lockfile it rewrites can add, upgrade or drop transitive packages too, and a
package can change its licence between versions. Each of those is a dependency
the PMC releases with, so each is checked against the ASF third-party
licensing policy (https://www.apache.org/legal/resolved.html), not only the
named ones.

The inputs are the base and head copies of each changed lockfile (`uv.lock`,
`package-lock.json`), the diff, and for Python packages the licences the agent
fetched (`uv.lock` records none). Everything here is a pure function of those.

Findings (severity in brackets):

* a changed package under a Category X licence [blocking], Category B, an
  unrecognised or missing licence, or a licence that differs from the old
  version's [major];
* Python packages with no licence data yet come back under `needs`, never as
  a pass;
* cheap flags for a malicious or hijacked release [major each]: a version
  uploaded inside the cooldown window, a version whose hashes changed while its
  number did not, a package resolved from somewhere other than the default
  registry or from a different source than before, an npm package that gains
  an install script, a new package whose name is one edit away from a package
  already in the lockfile, and a GitHub Actions `uses:` that leaves a full-SHA
  pin or changes owner.

The flags are prompts for a closer look, not proof: each names its evidence.
"""

import datetime as dt
import json
import re
import tomllib
from dataclasses import dataclass, field
from typing import Any

from . import diff as difflib
from .licence_policy import ASF, NONE, LicencePolicy

UV_LOCK = "uv.lock"
NPM_LOCK = "package-lock.json"
LOCKFILES = (UV_LOCK, NPM_LOCK)
DEFAULT_PYPI = "https://pypi.org/simple"
DEFAULT_NPM_HOST = "registry.npmjs.org"
DEFAULT_COOLDOWN_DAYS = 7
#: npm packages that build a bundle: with one in the lockfile, a `dev` package can be copied
#: into the shipped JavaScript, so `dev` no longer means "not distributed".
BUNDLERS = frozenset(
    {
        "webpack",
        "vite",
        "rollup",
        "esbuild",
        "parcel",
        "@parcel/core",
        "rolldown",
        "@rspack/core",
        "turbopack",
        "browserify",
        "@vercel/ncc",
        "tsup",
        "next",
    }
)

_BUMP_TITLE = re.compile(r"\bbump (\S+) from \S+ to \S+", re.IGNORECASE)
_UPDATES_BODY = re.compile(r"Updates? `([^`]+)` from", re.IGNORECASE)
_USES = re.compile(r"^\s*-?\s*uses:\s*['\"]?([^@'\"\s]+)@([^'\"\s#]+)")
_SHA = re.compile(r"^[0-9a-f]{40}$")


def lockfile_kind(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    return name if name in LOCKFILES else None


def normalise(name: str) -> str:
    """PEP 503 normalisation (npm names are already lower-case)."""
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    source: str | None = None
    hashes: frozenset[str] = frozenset()
    uploaded: dt.datetime | None = None
    licence: str | None = None
    install_script: bool = False
    local: bool = False
    dev: bool = False  # used only in development or CI, never by a runtime dependency path


def _time(value: Any) -> dt.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_uv(text: str) -> dict[tuple[str, str], Package]:
    """`(name, version)` → Package for every `[[package]]` entry of a `uv.lock`."""
    if not text.strip():
        return {}
    data = tomllib.loads(text)
    runtime = _uv_runtime(data)
    found: dict[tuple[str, str], Package] = {}
    for entry in data.get("package") or []:
        name, version = entry.get("name"), entry.get("version")
        if not isinstance(name, str) or not isinstance(version, str):
            continue
        source = entry.get("source") or {}
        registry = source.get("registry") if isinstance(source, dict) else None
        local = isinstance(source, dict) and any(
            k in source for k in ("virtual", "editable", "directory", "path")
        )
        if isinstance(source, dict) and not registry and not local:
            registry = source.get("git") or source.get("url")
        files = [entry.get("sdist")] if isinstance(entry.get("sdist"), dict) else []
        files += [w for w in entry.get("wheels") or [] if isinstance(w, dict)]
        hashes = frozenset(str(f["hash"]) for f in files if f.get("hash"))
        times = [t for t in (_time(f.get("upload-time")) for f in files) if t]
        found[(normalise(name), version)] = Package(
            name=normalise(name),
            version=version,
            source=registry,
            hashes=hashes,
            uploaded=min(times) if times else None,
            local=local,
            dev=runtime is not None and not local and normalise(name) not in runtime,
        )
    return found


def _names(deps: Any) -> list[str]:
    return [
        normalise(d["name"]) for d in deps or [] if isinstance(d, dict) and isinstance(d.get("name"), str)
    ]


def _uv_runtime(data: dict[str, Any]) -> set[str] | None:
    """Every package a workspace member needs at run time: its dependencies and extras, transitively.

    Dependency groups (`dev-dependencies`) are not followed, so a package reached only through
    them is development-only. Extras count as run time, because users install them. A workspace
    member that another package pulls in only through a dependency group (a shared test-tooling
    member, say) is no starting point either. With no workspace member in the lock there is
    nothing to start from, so None: every package is run time.
    """
    edges: dict[str, list[str]] = {}
    roots: list[str] = []
    grouped: set[str] = set()
    for entry in data.get("package") or []:
        name = entry.get("name")
        if not isinstance(name, str):
            continue
        key = normalise(name)
        targets = edges.setdefault(key, [])
        targets += _names(entry.get("dependencies"))
        for extra in (entry.get("optional-dependencies") or {}).values():
            targets += _names(extra)
        for group in (entry.get("dev-dependencies") or {}).values():
            grouped.update(_names(group))
        source = entry.get("source") or {}
        if isinstance(source, dict) and any(
            k in source for k in ("virtual", "editable", "directory", "path")
        ):
            roots.append(key)
    if not roots:
        return None
    roots = [r for r in roots if r not in grouped] or roots
    seen: set[str] = set()
    stack = [t for r in roots for t in edges.get(r, [])]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack += edges.get(current, [])
    return seen


def parse_npm(text: str) -> dict[tuple[str, str], Package]:
    """`(name, version)` → Package for every installed entry of a `package-lock.json` (v2/v3)."""
    if not text.strip():
        return {}
    data = json.loads(text)
    found: dict[tuple[str, str], Package] = {}
    for path, entry in (data.get("packages") or {}).items():
        if not path or not isinstance(entry, dict) or entry.get("link"):
            continue
        name = entry.get("name") or path.rsplit("node_modules/", 1)[-1]
        version = entry.get("version")
        if not isinstance(version, str):
            continue
        licence = entry.get("license")
        if isinstance(licence, dict):
            licence = licence.get("type")
        found[(name, version)] = Package(
            name=name,
            version=version,
            source=entry.get("resolved"),
            hashes=frozenset([entry["integrity"]]) if entry.get("integrity") else frozenset(),
            licence=licence if isinstance(licence, str) else None,
            install_script=bool(entry.get("hasInstallScript")),
            local=not path.startswith("node_modules/") and "/node_modules/" not in path,
            dev=bool(entry.get("dev")),
        )
    return found


PARSERS = {UV_LOCK: parse_uv, NPM_LOCK: parse_npm}


@dataclass
class Change:
    lockfile: str
    ecosystem: str
    name: str
    kind: str  # "added" | "removed" | "upgraded" | "downgraded" | "rehashed"
    old: str | None
    new: str | None
    named: bool
    flags: list[dict[str, Any]] = field(default_factory=list)
    dev: bool = False
    bundler: str | None = None  # a bundler in the same npm lockfile, which may ship dev packages

    def as_dict(self) -> dict[str, Any]:
        return {
            "lockfile": self.lockfile,
            "ecosystem": self.ecosystem,
            "package": self.name,
            "kind": self.kind,
            "old": self.old,
            "new": self.new,
            "named": self.named,
            "dev_only": self.dev,
            "bundler": self.bundler,
        }


def named_packages(title: str, body: str) -> set[str]:
    """The packages a Dependabot or Renovate PR says it updates (title and body)."""
    names = {m.group(1) for m in _BUMP_TITLE.finditer(title or "")}
    names |= {m.group(1) for m in _UPDATES_BODY.finditer(body or "")}
    return {normalise(n) for n in names} | names


def _version_key(version: str) -> tuple[Any, ...]:
    parts = re.split(r"[.+-]", version)
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts)


def _by_name(pkgs: dict[tuple[str, str], Package]) -> dict[str, dict[str, Package]]:
    out: dict[str, dict[str, Package]] = {}
    for (name, version), pkg in pkgs.items():
        if not pkg.local:
            out.setdefault(name, {})[version] = pkg
    return out


def _edit_distance_one(a: str, b: str) -> bool:
    """True when `a` and `b` differ by exactly one insertion, deletion, substitution or swap."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diffs = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        return (
            len(diffs) == 2
            and diffs[1] == diffs[0] + 1
            and a[diffs[0]] == b[diffs[1]]
            and a[diffs[1]] == b[diffs[0]]
        )
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))


def _source_host(source: str | None) -> str | None:
    if not source:
        return None
    match = re.match(r"^[a-z+]+://([^/]+)", source)
    return match.group(1).lower() if match else source


def compare(
    lockfile: str,
    old_text: str,
    new_text: str,
    named: set[str],
) -> tuple[list[Change], dict[str, Package], set[str]]:
    """The changes between two copies of one lockfile.

    Returns the changes, the new Package of each added or changed one (keyed
    `name@version`), and every package name the old lockfile already had.
    """
    kind = lockfile_kind(lockfile)
    if kind is None:
        raise ValueError(f"{lockfile}: not a supported lockfile ({', '.join(LOCKFILES)})")
    parse = PARSERS[kind]
    ecosystem = "pypi" if kind == UV_LOCK else "npm"
    old, new = _by_name(parse(old_text)), _by_name(parse(new_text))
    changes: list[Change] = []
    current: dict[str, Package] = {}
    for name in sorted(set(old) | set(new)):
        before, after = old.get(name, {}), new.get(name, {})
        is_named = name in named or normalise(name) in named
        gone = sorted(set(before) - set(after), key=_version_key)
        came = sorted(set(after) - set(before), key=_version_key)
        for version in sorted(set(before) & set(after), key=_version_key):
            if (
                before[version].hashes
                and after[version].hashes
                and before[version].hashes != after[version].hashes
            ):
                change = Change(lockfile, ecosystem, name, "rehashed", version, version, is_named)
                changes.append(change)
                current[f"{name}@{version}"] = after[version]
        while gone and came:
            was, now = gone.pop(0), came.pop(0)
            step = "upgraded" if _version_key(now) >= _version_key(was) else "downgraded"
            changes.append(Change(lockfile, ecosystem, name, step, was, now, is_named))
            current[f"{name}@{now}"] = after[now]
        for version in came:
            changes.append(Change(lockfile, ecosystem, name, "added", None, version, is_named))
            current[f"{name}@{version}"] = after[version]
        for version in gone:
            changes.append(Change(lockfile, ecosystem, name, "removed", version, None, is_named))
    return changes, current, set(old)


def _prior(change: Change, old_text: str) -> Package | None:
    if change.old is None:
        return None
    parse = PARSERS[lockfile_kind(change.lockfile) or UV_LOCK]
    return _by_name(parse(old_text)).get(change.name, {}).get(change.old)


_RANK = {"allowed": 0, "restricted": 1, None: 2, "prohibited": 3}
_ASF_LETTER = {"allowed": "A", "restricted": "B", "prohibited": "X", None: None}


_TOKEN = re.compile(r"\(|\)|[^\s()]+")


def expression_category(expression: str) -> str | None:
    """The ASF category letter (A, B, X) of an SPDX expression, or None."""
    return _ASF_LETTER[expression_class(expression, ASF)]


def expression_class(expression: str, policy: LicencePolicy) -> str | None:
    """An SPDX expression's class under `policy`: `OR` lets the project pick the best, `AND` needs all.

    `WITH <exception>` keeps the licence's category; `/` between names is read as `OR`, the way
    older npm packages write a dual licence. An expression that does not parse is uncategorised.
    """
    tokens = list(_TOKEN.findall(expression.replace("/", " OR ")))
    pos = 0

    def peek() -> str | None:
        return tokens[pos].upper() if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def primary() -> str | None:
        if peek() == "(":
            take()
            value = either()
            if peek() != ")":
                raise ValueError("unbalanced")
            take()
            return value
        if peek() in (None, ")", "AND", "OR", "WITH"):
            raise ValueError("expected a licence")
        value = policy.classify(take())
        if peek() == "WITH":
            take()
            take()
        return value

    def both() -> str | None:
        value = primary()
        while peek() == "AND":
            take()
            value = max(value, primary(), key=lambda c: _RANK[c])
        return value

    def either() -> str | None:
        value = both()
        while peek() == "OR":
            take()
            value = min(value, both(), key=lambda c: _RANK[c])
        return value

    try:
        result = either()
    except ValueError, IndexError:
        return None
    return result if pos == len(tokens) else None


def _licence_findings(
    change: Change, licence: str | None, before: str | None, policy: LicencePolicy
) -> list[dict[str, Any]]:
    """The findings one changed package's licence raises under `policy`.

    With no policy nothing is categorised: only a licence change is raised, as `minor`, and the
    skill asks the maintainer which rules apply. A development-only package under a policy with
    `dev_dependencies: relaxed` is not distributed, so a prohibited licence is `minor` and asks
    to confirm nothing bundles it, and a restricted or unrecognised one raises nothing more.
    An npm `dev` package next to a bundler gets no such relief: the bundler can copy it into
    the shipped JavaScript, so it is judged like any other.
    """
    scope = "dev-only, " if change.dev else ""
    where = (
        f"{change.name} {change.new} ({change.ecosystem}, {scope}{'named' if change.named else 'transitive'})"
    )
    relaxed = change.dev and policy.dev_relaxed and not change.bundler
    if change.dev and change.bundler:
        where += f" [{change.bundler} in the lockfile can bundle dev packages into the release]"
    cls = expression_class(licence, policy) if licence else None
    see = f"; check it against {policy.reference}" if policy.reference else ""
    out: list[tuple[str, str]] = []
    unrecognisable = not licence or licence.upper().startswith(
        ("SEE LICENSE", "UNLICENSED", "UNKNOWN", "NOASSERTION")
    )
    if not policy.known or (relaxed and cls != "prohibited"):
        pass
    elif unrecognisable:
        out.append(
            ("major", f"{where}: no recognisable licence ({licence or 'none recorded'}); check it by hand")
        )
    elif cls == "prohibited":
        if relaxed:
            out.append(
                (
                    "minor",
                    (
                        f"{where}: licence {licence} is {policy.label(cls)}; allowed only because a "
                        "development-only package is not distributed: confirm no release artefact bundles it"
                    ),
                )
            )
        else:
            out.append(
                ("blocking", f"{where}: licence {licence} is {policy.label(cls)} and cannot be released with")
            )
    elif cls == "restricted":
        detail = (
            "; allowed only in binary form, with a LICENSE entry for any convenience binary that bundles it"
            if policy.name == "asf"
            else "; check the conditions the policy sets for it"
        )
        out.append(("major", f"{where}: licence {licence} is {policy.label(cls)}{detail}"))
    elif cls is None:
        out.append(("major", f"{where}: licence {licence} is not listed by the licence policy{see}"))
    if before and licence and before.strip().upper() != licence.strip().upper():
        severity = "major" if policy.known and not relaxed else "minor"
        out.append((severity, f"{where}: licence changed from {before} to {licence} since {change.old}"))
    return [
        {
            "file": change.lockfile,
            "severity": severity,
            "finding_category": "Third-party license compliance",
            "reason": reason,
            "package": change.name,
            "version": change.new,
        }
        for severity, reason in out
    ]


def _flag(change: Change, reason: str) -> dict[str, Any]:
    return {
        "file": change.lockfile,
        "severity": "major",
        "finding_category": "Dependency supply-chain signals",
        "reason": f"{change.name} {change.new or change.old}: {reason}",
        "package": change.name,
        "version": change.new,
    }


def assess(
    lockfiles: dict[str, tuple[str, str]],
    *,
    title: str,
    body: str,
    licences: dict[str, Any] | None = None,
    opened: dt.datetime | None = None,
    cooldown_days: int = DEFAULT_COOLDOWN_DAYS,
    policy: LicencePolicy = NONE,
) -> dict[str, Any]:
    """Every lockfile's changeset, the licence and supply-chain findings, and what is still needed.

    `lockfiles` maps each changed lockfile's path to its (base, head) text.
    `licences` maps `name@version` (Python packages) to the licence the agent
    fetched, `None` where the index records none. `policy` is the licence policy in force
    (`licence_policy.resolve`); with none, licences are listed, not judged.
    """
    licences = licences or {}
    named = named_packages(title, body)
    changes: list[Change] = []
    findings: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    listed: list[dict[str, Any]] = []
    for path, (old_text, new_text) in sorted(lockfiles.items()):
        found, current, old_names = compare(path, old_text, new_text, named)
        bundler = (
            min((name for name, _ in parse_npm(new_text) if name in BUNDLERS), default=None)
            if lockfile_kind(path) == NPM_LOCK
            else None
        )
        changes += found
        old_norm = {normalise(n) for n in old_names}
        for change in found:
            if change.kind == "removed":
                continue
            pkg = current[f"{change.name}@{change.new}"]
            change.dev = pkg.dev
            change.bundler = bundler if change.ecosystem == "npm" else None
            prior = _prior(change, old_text)
            if change.kind == "rehashed":
                findings.append(
                    _flag(
                        change,
                        "the files of an unchanged version have new hashes, "
                        "so the release was replaced after publication",
                    )
                )
                continue
            # Licence
            if change.ecosystem == "npm":
                findings += _licence_findings(change, pkg.licence, prior.licence if prior else None, policy)
                listed.append(_listing(change, pkg.licence, policy))
            else:
                key = f"{change.name}@{change.new}"
                wanted = [key] + ([f"{change.name}@{change.old}"] if change.old else [])
                absent = [k for k in wanted if k not in licences]
                for k in absent:
                    name, _, version = k.rpartition("@")
                    missing.append({"package": name, "version": version})
                if not absent:
                    before = licences.get(f"{change.name}@{change.old}") if change.old else None
                    findings += _licence_findings(change, licences[key], before, policy)
                    listed.append(_listing(change, licences[key], policy))
            # Supply-chain signals
            if change.ecosystem == "pypi":
                if pkg.source and pkg.source.rstrip("/") != DEFAULT_PYPI:
                    findings.append(_flag(change, f"resolved from {pkg.source}, not {DEFAULT_PYPI}"))
                elif prior and prior.source != pkg.source:
                    findings.append(_flag(change, f"source moved from {prior.source} to {pkg.source}"))
            else:
                host = _source_host(pkg.source)
                if host and host != DEFAULT_NPM_HOST:
                    findings.append(_flag(change, f"resolved from {host}, not {DEFAULT_NPM_HOST}"))
                elif prior and _source_host(prior.source) != host:
                    findings.append(
                        _flag(change, f"source moved from {_source_host(prior.source)} to {host}")
                    )
                if pkg.install_script and not (prior and prior.install_script):
                    findings.append(
                        _flag(
                            change,
                            "runs an install script (`hasInstallScript`), which the previous version did not"
                            if prior
                            else "is new and runs an install script (`hasInstallScript`)",
                        )
                    )
            if opened and pkg.uploaded and (opened - pkg.uploaded) < dt.timedelta(days=cooldown_days):
                age = opened - pkg.uploaded
                findings.append(
                    _flag(
                        change,
                        f"uploaded {pkg.uploaded:%Y-%m-%d %H:%M}Z, "
                        f"{age.days} day(s) before the PR opened: inside the "
                        f"{cooldown_days}-day cooldown",
                    )
                )
            if change.kind == "added" and len(change.name) >= 5:
                near = sorted(
                    o
                    for o in old_norm
                    if o != normalise(change.name) and _edit_distance_one(normalise(change.name), o)
                )
                if near:
                    findings.append(
                        _flag(
                            change,
                            f"is new and its name is one edit from "
                            f"{', '.join(near)} already in the lockfile (possible typosquat)",
                        )
                    )
    return {
        "named": sorted(named),
        "changes": [c.as_dict() for c in changes],
        "summary": summarise(changes),
        "findings": findings,
        "needs_licences": missing,
        "licences": listed,
        "licence_policy": policy.as_dict(),
        "ask_licence_policy": not policy.known,
    }


def _listing(change: Change, licence: str | None, policy: LicencePolicy) -> dict[str, Any]:
    return {
        "package": change.name,
        "version": change.new,
        "licence": licence,
        "class": expression_class(licence, policy) if licence and policy.known else None,
        "dev_only": change.dev,
    }


def summarise(changes: list[Change]) -> dict[str, Any]:
    """Counts per lockfile: what the title named, and what came along with it."""
    out: dict[str, Any] = {}
    for change in changes:
        entry = out.setdefault(change.lockfile, {"named": 0, "transitive": {}})
        if change.named:
            entry["named"] += 1
        else:
            entry["transitive"][change.kind] = entry["transitive"].get(change.kind, 0) + 1
    return out


def action_pin_findings(files: list[difflib.DiffFile]) -> list[dict[str, Any]]:
    """A GitHub Actions `uses:` that leaves a full-SHA pin or changes owner [major]."""
    findings: list[dict[str, Any]] = []
    for f in files:
        if not (f.path.startswith(".github/") and f.path.endswith((".yml", ".yaml"))):
            continue
        removed = [m for m in (_USES.match(line.text) for line in f.lines if line.kind == "-") if m]
        for line in f.lines:
            if line.kind != "+":
                continue
            match = _USES.match(line.text)
            if not match or match.group(1).startswith(("./", "docker://")):
                continue
            action, ref = match.group(1), match.group(2)
            repo = "/".join(action.split("/")[:2]).lower()
            olds = [
                m
                for m in removed
                if "/".join(m.group(1).split("/")[:2]).lower().split("/")[-1] == repo.split("/")[-1]
            ]
            reason = None
            if any(_SHA.match(m.group(2)) for m in olds) and not _SHA.match(ref):
                reason = f"`{action}` moves from a full-SHA pin to `{ref}`, a mutable ref"
            elif olds and all("/".join(m.group(1).split("/")[:2]).lower() != repo for m in olds):
                reason = f"`{action}` changes owner (was `{olds[0].group(1)}`)"
            if reason:
                findings.append(
                    {
                        "file": f.path,
                        "line": line.new,
                        "severity": "major",
                        "finding_category": "Dependency supply-chain signals",
                        "reason": reason,
                    }
                )
    return findings
