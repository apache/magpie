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
"""The loaded release configuration: raw values, defaults, derived values."""

import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from release_config import mdconfig as md
from release_config import versions

RMC = "release-management-config.md"
BUILD = "release-build.md"
TRAINS = "release-trains.md"
PMC_ROSTER = "pmc-roster.md"
PROJECT = "project.md"

# Defaults the templates and skills state for optional keys. Required keys
# (checked per skill) never get a default.
CONFIG_DEFAULTS: dict[str, Any] = {
    "git_upstream_remote": "origin",
    "release_vote_backend": "manual",
    "keyserver": "keys.openpgp.org",
    "automated_release_signing": "off",
    "vote_verification_skill": "magpie-release-management:verify-rc",
    "release_approver_roster_path": "<project-config>/pmc-roster.md",
}
DIST_BACKENDS = ("svnpubsub", "atr", "github-releases", "s3", "self-hosted")
# The ASF distribution backends; both mirror dist/release to archive.apache.org.
ASF_DIST_BACKENDS = ("svnpubsub", "atr")
ASF_ARCHIVE_DEFAULT = "https://archive.apache.org/dist/<project>/"
ORG_MANIFEST = "organization.md"

_DIGEST = re.compile(r"^(sha\d+|sha3-\d+|sha-\d+|md5|sha1|blake2\w*)$", re.IGNORECASE)


@dataclass
class BuildConfig:
    found: bool
    table: dict[str, Any] = field(default_factory=dict)
    sections: dict[str, bool] = field(default_factory=dict)
    build_command: str | None = None
    build_command_declared: bool = False
    release_variables: dict[str, str] = field(default_factory=dict)
    expected_artefacts: list[dict[str, str]] = field(default_factory=list)
    digest_set: list[str] = field(default_factory=list)
    convenience_artefacts: list[dict[str, Any]] = field(default_factory=list)
    release_components: list[dict[str, Any]] = field(default_factory=list)
    template_example_skipped: bool = False
    # verify-rc: the free-form sections, parsed once here rather than read by the agent.
    optional_artefacts: list[str] = field(default_factory=list)
    binary_prohibit: list[str] = field(default_factory=list)
    binary_accept: list[str] = field(default_factory=list)
    rat_config_path: str | None = None
    rat_excludes_path: str | None = None
    source_tree_validators: list[str] = field(default_factory=list)

    def value(self, key: str, default: Any = None) -> Any:
        value = self.table.get(key)
        return default if value in (None, "", []) else value

    @property
    def source_archive_method(self) -> str:
        return str(self.value("source_archive_method", "git-archive"))

    @property
    def reproducibility_source(self) -> str:
        default = "on" if self.source_archive_method == "git-archive" else "off"
        return str(self.value("reproducibility_source", default))

    @property
    def reproducibility_binaries(self) -> str:
        return str(self.value("reproducibility_binaries", "off"))

    def for_release(self, version: str | None) -> BuildConfig:
        """Resolve declared tokens before the renderer applies each artefact's own version."""
        if not self.release_variables or not version:
            return self
        if not versions.SOURCE_VERSION.fullmatch(version) or not versions.is_source_version(version):
            raise md.ReleaseVariableError("release-build.md § Release variables requires a valid source version")
        values = {name: version if value == "<version>" else value for name, value in self.release_variables.items()}

        def expand(text: str) -> str:
            return re.sub(r"<([A-Za-z_][A-Za-z0-9_.-]*)>", lambda m: values.get(m[1], m[0]), text)

        fields = {"name", "build_command", "verification_command", "stage_command", "publish_command"}
        table = self.table.copy()
        if isinstance(prefix := table.get("source_archive_prefix"), str):
            table["source_archive_prefix"] = expand(prefix)
        return replace(
            self,
            table=table,
            build_command=expand(self.build_command) if self.build_command else None,
            expected_artefacts=[a | {"name": expand(a["name"])} for a in self.expected_artefacts],
            optional_artefacts=[expand(name) for name in self.optional_artefacts],
            convenience_artefacts=[
                {key: expand(value) if key in fields and isinstance(value, str) else value for key, value in entry.items()}
                for entry in self.convenience_artefacts
            ],
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "found": self.found,
            "sections": self.sections,
            "build_command": self.build_command,
            **({"release_variables": self.release_variables} if self.release_variables else {}),
            "expected_artefacts": self.expected_artefacts,
            "digest_set": self.digest_set,
            "source_archive_method": self.source_archive_method,
            "source_archive_format": str(self.value("source_archive_format", "tar.gz")),
            "source_archive_prefix": self.value("source_archive_prefix"),
            "export_ignore_reviewed": self.value("export_ignore_reviewed"),
            "reproducibility_source": self.reproducibility_source,
            "reproducibility_binaries": self.reproducibility_binaries,
            "convenience_artefacts": self.convenience_artefacts,
            "release_components": self.release_components,
            "rat_config_path": self.rat_config_path,
            "rat_excludes_path": self.rat_excludes_path,
            "source_tree_validators": self.source_tree_validators,
        }


def _expected_artefacts(block: str | None) -> list[dict[str, str]]:
    """Filenames in backticks (no spaces, has a dot), kind from the words after each."""
    if not block:
        return []
    spans = [(m.start(), m.end(), m.group(1).strip()) for m in re.finditer(r"`([^`]+)`", block)]
    spans = [s for s in spans if " " not in s[2] and "." in s[2] and not s[2].startswith(("http", "-"))]
    out: list[dict[str, str]] = []
    for index, (_, end, name) in enumerate(spans):
        tail = block[end : spans[index + 1][0] if index + 1 < len(spans) else len(block)]
        convenience = re.search(r"\bconvenience\b", tail, re.IGNORECASE) and not re.search(r"\bno convenience\b", tail, re.IGNORECASE)
        out.append({"name": name, "kind": "convenience" if convenience else "source"})
    return out


#: Step 6's fixed baseline: a backticked baseline entry in § Binary-exclude list is prose, not an extra glob.
BINARY_BASELINE = frozenset(
    {".class", ".jar", ".so", ".dylib", ".dll", ".exe", ".pyc", "__pycache__", "*.class", "*.jar", "*.so", "*.dylib", "*.dll", "*.exe", "*.pyc"}
)


def _tokens_with_tails(block: str | None) -> list[tuple[str, str, str]]:
    """(text before, token, text after up to the next token) for every backticked token of `block`."""
    if not block:
        return []
    spans = [(m.start(), m.end(), m.group(1).strip()) for m in re.finditer(r"`([^`]+)`", block)]
    out: list[tuple[str, str, str]] = []
    for index, (start, end, token) in enumerate(spans):
        before = block[spans[index - 1][1] if index else 0 : start]
        after = block[end : spans[index + 1][0] if index + 1 < len(spans) else len(block)]
        out.append((before, token, after))
    return out


def _optional_artefacts(block: str | None) -> list[str]:
    """Expected-artefact names whose own attributes say `optional`; unmarked entries are required."""
    names = {a["name"] for a in _expected_artefacts(block)}
    out: list[str] = []
    for _, token, after in _tokens_with_tails(block):
        if token in names and re.search(r"\boptional\b", after, re.IGNORECASE):
            out.append(token)
    return out


#: A new list item: the bullet (or number) that opens a line of the block.
_NEW_ITEM = re.compile(r"\n(?:[-*+]|\d+[.)])\s")
_ACCEPT_MARKER = re.compile(r"\b(?:accept(?:ed|able)?|exceptions?)\b", re.IGNORECASE)
#: A negation earlier in the same clause (`no exceptions accepted`, `not an accepted exception`).
_NEGATED_BEFORE = re.compile(r"\b(?:no|non|not|never|without|none|nor|neither)\b[^,;:()\u2013\u2014.!?]*$", re.IGNORECASE)
#: A negative answer right after the marker (`accepted: no`, `exception: none`).
_NEGATED_AFTER = re.compile(r"^\s*[:=]?\s*(?:no|none|not|never|false)\b", re.IGNORECASE)


def _accepted(after: str) -> bool:
    """Whether the words after a token, up to the end of its own list item, affirm an exception.

    Fails closed: a marker any negation governs (`prohibited; no exceptions
    accepted`) is not an authorization, and the scope never runs into the
    next bullet, so a neighbour's wording cannot accept this entry.
    """
    scope = _NEW_ITEM.split(after, maxsplit=1)[0]
    for marker in _ACCEPT_MARKER.finditer(scope):
        if _NEGATED_BEFORE.search(scope[: marker.start()]) or _NEGATED_AFTER.match(scope[marker.end() :]):
            continue
        return True
    return False


def _binary_exclude(block: str | None) -> tuple[list[str], list[str]]:
    """§ Binary-exclude list → (extra prohibited globs, known-accepted exceptions).

    A backticked path or glob is an exception only when the words after it, in
    its own list item, affirm `accepted` / `exception` with no negation; else
    it is an extra prohibited glob. Baseline entries named in prose are
    already scanned and are not repeated. `block` keeps its line breaks.
    """
    prohibit: list[str] = []
    accept: list[str] = []
    for _, token, after in _tokens_with_tails(block):
        if re.search(r"\s", token) or token in BINARY_BASELINE or not re.search(r"[./*]", token):
            continue
        target = accept if _accepted(after) else prohibit
        if token not in target:
            target.append(token)
    return prohibit, accept


def _rat_paths(block: str | None) -> tuple[str | None, str | None]:
    """§ Apache RAT configuration → (RAT config path, RAT excludes path).

    The excludes path is the first backticked token the words before it call
    an exclude (`excludes file:`, `with excludes in`); the config path is the
    first other one.
    """
    config: str | None = None
    excludes: str | None = None
    for before, token, _ in _tokens_with_tails(block):
        if excludes is None and re.search(r"exclude", before, re.IGNORECASE):
            excludes = token
        elif config is None:
            config = token
    return config, excludes


def _validators(table: dict[str, Any], lines: list[str] | None) -> list[str]:
    """`source_tree_validators`: a table row, else a YAML list in the section's first unquoted fence."""
    value = table.get("source_tree_validators")
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str) and value:
        return [value]
    fence = md.first_fence(lines)
    if not fence:
        return []
    out: list[str] = []
    inside = False
    for raw in fence.splitlines():
        stripped = raw.strip()
        if re.fullmatch(r"source_tree_validators:\s*(\[\])?", stripped):
            inside = True
            continue
        if inside and stripped.startswith("- "):
            item = stripped[2:].strip()
            if len(item) >= 2 and item[0] == item[-1] and item[0] in "\"'":
                item = item[1:-1]
            out.append(item)
        elif inside and stripped and not stripped.startswith("#"):
            break
    return out


def load_build(text: str | None) -> BuildConfig:
    if text is None:
        return BuildConfig(found=False)
    build = BuildConfig(found=True, table=md.table_values(text))
    names = {
        "source_archive": "Source archive",
        "build_invocation": "Build invocation",
        "convenience_artefacts": "Convenience artefacts",
        "release_components": "Release components",
        "expected_artefacts": "Expected artefact",
        "digest_set": "Digest set",
        "reproducibility_checks": "Reproducibility checks",
        "binary_exclude": "Binary-exclude",
        "rat_configuration": "RAT configuration",
        "source_tree_validators": "Source-tree validators",
    }
    sections = {key: md.section_lines(text, title) for key, title in names.items()}
    build.sections = {key: lines is not None for key, lines in sections.items()}

    build.release_variables = md.release_variables(md.section_lines(text, "Release variables"))

    # build_command: a table key, else the section's first unquoted fence.
    if "build_command" in build.table:
        build.build_command_declared = True
        build.build_command = build.table["build_command"] or None
    elif sections["build_invocation"] is not None:
        build.build_command_declared = True
        build.build_command = md.first_fence(sections["build_invocation"])

    if build.table.get("expected_artefacts"):
        build.expected_artefacts = [{"name": n, "kind": "source" if i == 0 else "convenience"} for i, n in enumerate(build.table["expected_artefacts"])]
    else:
        build.expected_artefacts = _expected_artefacts(md.first_list_block(sections["expected_artefacts"]))

    if build.table.get("digest_set"):
        build.digest_set = [d.lower() for d in build.table["digest_set"]]
    else:
        tokens = md.backtick_tokens(md.first_text_block(sections["digest_set"]))
        build.digest_set = [t.lower() for t in tokens if _DIGEST.match(t)]

    if not build.table.get("expected_artefacts"):
        build.optional_artefacts = _optional_artefacts(md.first_list_block(sections["expected_artefacts"]))
    build.binary_prohibit, build.binary_accept = _binary_exclude(md.first_text_block(sections["binary_exclude"], sep="\n"))
    build.rat_config_path, build.rat_excludes_path = _rat_paths(md.first_text_block(sections["rat_configuration"]))
    build.source_tree_validators = _validators(build.table, sections["source_tree_validators"])

    fence = md.first_fence(sections["convenience_artefacts"], "yaml")
    entries = md.parse_yaml_list(fence, "convenience_artefacts") if fence else None
    for entry in entries or []:
        if "<project>" in str(entry.get("name", "")):
            build.template_example_skipped = True
            continue
        if "reproducibility" not in entry or entry["reproducibility"] in (None, ""):
            entry["reproducibility"] = build.reproducibility_binaries
        build.convenience_artefacts.append(entry)
    fence = md.first_fence(sections["release_components"], "yaml")
    build.release_components = (md.parse_yaml_list(fence, "release_components") if fence else None) or []
    return build


def parse_time(value: str) -> datetime:
    """`2026-06-11 09:45 UTC`, `2026-06-11T09:45:00Z`, `…+00:00` → aware UTC datetime."""
    text = value.strip().replace(" UTC", "").replace("UTC", "").strip()
    text = text.replace("Z", "+00:00")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?", text):
        text = text.replace(" ", "T")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def plus_one_hour(value: str) -> str:
    return iso(parse_time(value) + timedelta(hours=1))


#: A list item marker at the start of a (stripped) line.
_BULLET = re.compile(r"[-*]\s+(?=\S)")


def render_dist_url(template: str, version: str, rc: str | None, bucket: str, project: str | None = None) -> str:
    """Render `release_dist_url_template` for staging (`rc` set) or the final release (`rc` None).

    `<bucket>` → `dev` / `release`; `<project>` → `project` (`project_dist_name`)
    when given, as the release-management renderers substitute it. A template that spells the RC itself
    (`<version>-<rcN>`) gets the RC substituted there, or the `-<rcN>` segment
    stripped for the release URL; otherwise `<version>` becomes `<version>-rcN`
    for staging and plain `<version>` for the release.
    """
    url = template.replace("<bucket>", bucket)
    if project:
        url = url.replace("<project>", project)
    rc_marker = re.search(r"-?<rc ?N>|-?<rcN>|-?rc<N>", url)
    if rc_marker:
        marker = rc_marker.group(0)
        replacement = ("-" + rc if marker.startswith("-") else rc) if rc else ""
        return url.replace(marker, replacement).replace("<version>", version)
    return url.replace("<version>", f"{version}-{rc}" if rc else version)


@dataclass
class Loaded:
    resolver: md.Resolver
    sources: dict[str, str | None]
    raw: dict[str, Any]
    build: BuildConfig
    organization: str
    trains_text: str | None
    user_text: str | None
    automated_signing_offered: bool = False
    automated_signing_source: str = "framework default"

    def present(self, key: str) -> bool:
        value = self.raw.get(key)
        return value not in (None, "", [])

    def get(self, key: str) -> Any:
        if self.present(key):
            return self.raw[key]
        return CONFIG_DEFAULTS.get(key)

    @property
    def is_asf(self) -> bool:
        """`project.md` → `organization: ASF` — the one ASF-identity rule."""
        return self.organization.upper() == "ASF"

    @property
    def non_asf(self) -> bool:
        return not self.is_asf

    @property
    def approver_roster_path(self) -> str:
        """`release_approver_roster_path`, default `<project-config>/pmc-roster.md`."""
        return str(self.get("release_approver_roster_path"))

    @property
    def signing_mode(self) -> str:
        enabled = str(self.get("automated_release_signing")) == "enabled"
        return "ci-automated" if self.automated_signing_offered and enabled else "rm-key"

    def release_lines(self) -> list[str]:
        """One entry per bullet of § Release branches currently in flight.

        A bullet starts only at the beginning of a line, so a ` - ` or ` * `
        inside a bullet's text stays in it, and a wrapped line continues the
        bullet above it.
        """
        section = md.section_lines(self.trains_text, "Release branches currently in flight")
        block = md.first_text_block(section, sep="\n")
        if block is None and self.trains_text is not None and md.section_lines(self.trains_text, "Release branches") is None:
            block = md.first_text_block(self.trains_text.splitlines(), sep="\n")
        if not block:
            return []
        lines: list[str] = []
        for row in block.split("\n"):
            bullet = _BULLET.match(row)
            if bullet:
                lines.append(row[bullet.end() :])
            elif lines:
                lines[-1] = f"{lines[-1]} {row}"
            else:
                lines.append(row)
        return [line.strip() for line in lines if line.strip()]

    def config_with_defaults(self) -> dict[str, Any]:
        merged = dict(CONFIG_DEFAULTS)
        merged.update({k: v for k, v in self.raw.items() if v not in (None, "", [])})
        return merged


#: Where a marketplace install materialises the framework (magpie-security-tools' session hook).
MARKETPLACE_FRAMEWORK = Path("~/.cache/apache-magpie/framework/current")


def _framework_roots(project_root: Path) -> list[Path]:
    """Where the framework's `organizations/` may live.

    This checkout, the adopter's snapshot, the repo itself, then the marketplace
    framework copy, which a tool installed as a dependency cannot reach through
    its own `__file__`.
    """
    candidates = [
        Path(__file__).resolve().parents[4],
        project_root / ".apache-magpie",
        project_root,
        MARKETPLACE_FRAMEWORK.expanduser(),
    ]
    return [root for root in candidates if (root / "organizations").is_dir()]


def org_manifest_chain(resolver: md.Resolver, organization: str) -> list[tuple[Path, str]]:
    """The organization manifests in resolution order, each with a display label: in-tree, then adopter-local."""
    chain: list[tuple[Path, str]] = []
    rel = f"organizations/{organization}/{ORG_MANIFEST}"
    for root in _framework_roots(resolver.project_root)[:1]:
        path = root / rel
        if path.is_file():
            chain.append((path, f"<framework>/{rel}"))
    local = resolver.find(rel)
    if local is not None:
        chain.append((local, resolver.display(local) or str(local)))
    return chain


def automated_signing(project_text: str | None, resolver: md.Resolver, organization: str) -> tuple[bool, str]:
    """`release_process.automated_signing`: project.md → organization manifest → framework default (not offered)."""
    declared = md.nested_key_declared(project_text, "release_process", "automated_signing")
    if declared is not None:
        return declared, "project.md"
    for path, label in org_manifest_chain(resolver, organization):
        declared = md.nested_key_declared(md.read_text(path), "release_process", "automated_signing")
        if declared is not None:
            return declared, label
    return False, "framework default"


def load(project_root: Path, config_dir: Path | None, user_config: str | None) -> Loaded:
    resolver = md.Resolver(project_root, config_dir)
    paths = {name: resolver.find(name) for name in (RMC, BUILD, TRAINS, PMC_ROSTER, PROJECT)}
    user_path = md.user_config_path(user_config, resolver)
    texts = {name: md.read_text(path) for name, path in paths.items()}
    sources = {name: resolver.display(path) for name, path in paths.items()}
    sources["user.md"] = str(user_path) if user_path else None
    organization = md.organization(texts[PROJECT])
    offered, offered_source = automated_signing(texts[PROJECT], resolver, organization)
    return Loaded(
        resolver=resolver,
        sources=sources,
        raw=md.table_values(texts[RMC]) if texts[RMC] is not None else {},
        build=load_build(texts[BUILD]),
        organization=organization,
        trains_text=texts[TRAINS],
        user_text=md.read_text(user_path),
        automated_signing_offered=offered,
        automated_signing_source=offered_source,
    )
