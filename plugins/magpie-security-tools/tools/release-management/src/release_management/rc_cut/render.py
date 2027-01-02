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
"""Render every block release-rc-cut emits, from `release-config load --skill rc-cut`.

The functions are pure: they take the loaded configuration (the JSON
`release-config load` prints) and the facts the agent supplies, and return
the step's JSON contract plus `text`, the block shown to the release manager.
Nothing here runs a command, reads a key or touches the network.
"""

import posixpath
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from release_management.own_terminal import is_working_copy, tool_command
from release_management.shell import comment, dq, w
from release_management.validation import configured_slug

PROHIBITED_DIGESTS = frozenset({"md5", "sha1"})
ALLOWED_DIGESTS = frozenset({"sha512", "sha256"})
DIST_DEV_PREFIX = "/repos/dist/dev/"
SHA512_HEX = re.compile(r"[0-9a-fA-F]{128}")
DIGEST_TOOLS = {"sha512": "sha512sum", "sha256": "sha256sum"}
STOP_ON = ["differs", "DIFFERS"]
REBUILD_SRC = "rebuild/src"
_UNRESOLVED_PLACEHOLDER = re.compile(r"<[A-Za-z0-9_.-]+>")
_RC_NUMBER = re.compile(r"rc[1-9][0-9]*")


def _has_control(value: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in value)


def _valid_component_version(value: str) -> bool:
    """Whether a component version is a concrete, single-token value."""
    return (
        bool(value)
        and not any(char.isspace() for char in value)
        and not _has_control(value)
        and "<" not in value
        and ">" not in value
    )


def _valid_git_ref_name(name: str) -> bool:
    """Apply git-check-ref-format's ref rules without invoking Git."""
    if (
        not name
        or name.startswith(("/", "-"))
        or name.endswith(("/", "."))
        or "//" in name
        or ".." in name
        or "@{" in name
        or "\\" in name
        or "<" in name
        or ">" in name
        or any(char.isspace() or char in "~^:?*[" for char in name)
        or _has_control(name)
    ):
        return False
    return all(part and not part.startswith(".") and not part.endswith(".lock") for part in name.split("/"))


def _reject_unresolved(rendered: str, *, field: str) -> str:
    """Refuse any `<...>` placeholder left in a rendered command."""
    match = _UNRESOLVED_PLACEHOLDER.search(rendered)
    if match:
        raise RenderError(f"unresolved placeholder {match.group(0)} in {field}")
    return rendered


class RenderError(ValueError):
    """The configuration asks for something the skill must refuse to emit."""


@dataclass
class RcCut:
    """The resolved inputs every rc-cut block is rendered from."""

    version: str
    rc: str
    meta: dict[str, Any]
    config: dict[str, Any] = field(default_factory=dict)
    build: dict[str, Any] = field(default_factory=dict)
    upstream: str = "<upstream>"
    project: str = "<project>"
    framework: str | None = None

    @classmethod
    def from_load(
        cls,
        loaded: dict[str, Any],
        *,
        upstream: str | None = None,
        project: str | None = None,
        framework: str | None = None,
    ) -> RcCut:
        meta = loaded.get("metadata") or {}
        version, rc = meta.get("version"), meta.get("rc_number")
        wave = bool(meta.get("wave_tag") and meta.get("release_components"))
        if not version or (not rc and not wave):
            raise RenderError(
                "release-config load output has no version / rc_number (rc_number is optional only for a configured wave): "
                "run it with --skill rc-cut <version> <rcN>"
            )
        cut = cls(
            version=str(version),
            rc=str(rc or ""),
            meta=meta,
            config=loaded.get("config") or {},
            build=loaded.get("build") or {},
            upstream=upstream or "<upstream>",
            project=project or "<project>",
            framework=framework or None,
        )
        if framework and is_working_copy(framework):
            raise RenderError(
                f"--framework {framework} is the copy the skills run inside the sandbox: leave the option out, "
                "or pass the release manager's own checkout of the framework"
            )
        _ = cut.release_tags  # validate the optional wave model at the load boundary
        return cut

    @property
    def repro(self) -> str:
        """The `repro-archive` invocation, from the installed plugin or the RM's own checkout."""
        return tool_command("reproducible-archive", "repro-archive", self.framework)

    def epoch_from_tool(self) -> str:
        return f'export SOURCE_DATE_EPOCH="$({self.repro} epoch --ref {dq(self.tag)})"'

    @property
    def tag(self) -> str:
        """The source/wave tag; unchanged for a conventional release."""
        return str(self.meta.get("wave_tag") or f"{self.version}-{self.rc}")

    @property
    def components(self) -> list[dict[str, str]]:
        """Resolved component identities for an optional multi-component wave."""
        raw = self.meta.get("release_components") or []
        if bool(raw) != bool(self.meta.get("wave_tag")):
            raise RenderError("release waves require both wave_tag and release_components")
        out: list[dict[str, str]] = []
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise RenderError(f"release_components entry {index + 1} is not an object")
            component = {key: str(entry.get(key) or "") for key in ("name", "version", "rc_number", "rc_tag")}
            component["name"] = component["name"].strip()
            missing = [key for key, value in component.items() if not value]
            if missing:
                raise RenderError(f"release_components entry {index + 1} is missing {', '.join(missing)}")
            if component["rc_number"] == "auto":
                raise RenderError(
                    "run rc-cut resolve-tags with --refs-dir before rendering a wave with auto RCs"
                )
            for key, value in component.items():
                _reject_unresolved(value, field=f"release_components[{index}].{key}")
            if not _valid_component_version(component["version"]):
                raise RenderError(
                    f"release component {component['name']!r} has invalid version {component['version']!r}"
                )
            if not _RC_NUMBER.fullmatch(component["rc_number"]):
                raise RenderError(
                    f"release component {component['name']!r} has invalid rc_number {component['rc_number']!r}"
                )
            if not _valid_git_ref_name(component["rc_tag"]):
                raise RenderError(
                    f"release component {component['name']!r} has invalid git tag ref {component['rc_tag']!r}"
                )
            out.append(component)
        names = [component["name"] for component in out]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise RenderError(
                f"release component names must be unique; duplicate: {', '.join(map(repr, duplicates))}"
            )
        return out

    @property
    def release_tags(self) -> list[str]:
        """Every tag Step 0 must check and Step 2 must create."""
        tags = [self.tag, *(entry["rc_tag"] for entry in self.components)]
        if not _valid_git_ref_name(self.tag):
            raise RenderError(f"wave_tag has invalid git tag ref {self.tag!r}")
        if len(tags) != len(set(tags)):
            raise RenderError("wave_tag and component rc_tag values must be unique")
        return tags

    @property
    def atr_project(self) -> str:
        """The ATR product, defaulting to the release skill's ``<project>`` slug."""
        return configured_slug(self.config, key="atr_project", fallback=self.project, error=RenderError)

    @property
    def rc_label(self) -> str:
        """`rc1` → `RC1`, as the tag message and release title spell it."""
        return "RC" + self.rc[2:] if self.rc.lower().startswith("rc") else self.rc

    @property
    def artefacts(self) -> list[str]:
        return [
            _reject_unresolved(self.render(a), field="expected artefact name")
            for a in self.meta.get("expected_artefacts") or []
        ]

    @property
    def source_artefact(self) -> str:
        """The canonical source artefact: the first `expected_artefacts` entry the build marks `source`."""
        kinds = [a.get("kind") for a in self.build.get("expected_artefacts") or [] if isinstance(a, dict)]
        for name, kind in zip(self.artefacts, kinds, strict=False):
            if kind == "source":
                return name
        return self.artefacts[0] if self.artefacts else "<source-artefact-filename>"

    @property
    def digests(self) -> list[str]:
        digests = [str(d).strip().lower() for d in self.meta.get("digest_set") or ["sha512"]]
        bad = sorted(set(digests) & PROHIBITED_DIGESTS)
        if bad:
            raise RenderError(
                f"digest_set lists prohibited digest(s) {', '.join(bad)}: MD5 and SHA-1 are never emitted (Golden rule 3)"
            )
        unknown = sorted(set(digests) - ALLOWED_DIGESTS)
        if unknown:
            raise RenderError(
                f"digest_set lists unsupported digest(s) {', '.join(repr(d) for d in unknown)}: "
                f"only {' and '.join(sorted(ALLOWED_DIGESTS, reverse=True))} are emitted"
            )
        return digests

    @property
    def ci_automated(self) -> bool:
        return self.meta.get("signing_mode") == "ci-automated"

    @property
    def remote(self) -> str:
        return str(self.meta.get("git_upstream_remote") or "origin")

    def render(self, text: Any) -> str:
        """Substitute the release placeholders a config value may carry."""
        return (
            str(text)
            .replace("<version>-<rcN>", self.tag)
            .replace("<version>", self.version)
            .replace("<rcN>", self.rc)
            .replace("<project>", self.project)
            .replace("<upstream>", self.upstream)
        )

    def own_version(self, entry: dict[str, Any]) -> str:
        """A convenience artefact's own `version` (`<version>` rendered), default the release version."""
        return self.render(entry.get("version") or self.version)

    def render_entry(self, entry: dict[str, Any], text: Any) -> str:
        """`render`, with `<version>` standing for the entry's own version rather than the source one."""
        return self.render(str(text).replace("<version>", self.own_version(entry)))

    def convenience(self) -> list[dict[str, Any]]:
        out = []
        for entry in self.meta.get("convenience_artefacts") or []:
            if not isinstance(entry, dict):
                continue
            name = _reject_unresolved(
                self.render_entry(entry, entry.get("name", "")),
                field="convenience artefact name",
            )
            out.append(entry | {"name": name})
        return out

    def entry_mode(self, entry: dict[str, Any]) -> str:
        """An entry's reproducibility mode: its own, else `reproducibility_binaries`, else `off`."""
        return str(entry.get("reproducibility") or self.meta.get("reproducibility_binaries") or "off")


def _parse_tags(refs: str, prefix: str) -> set[str]:
    """A successful empty read is evidence. A missing file or a different prefix is not."""
    tags: set[str] = set()
    for line in refs.split("\n"):
        if not line:
            continue
        tag = line.removeprefix("refs/tags/")
        if tag == line or not tag.startswith(prefix) or not _valid_git_ref_name(tag):
            raise RenderError(f"expected refs/tags/ lines for {prefix!r}, rerun the tags read")
        tags.add(tag)
    return tags


def _next_rc(pattern: str, tags: set[str]) -> str:
    """Advance past the highest exact match, even if an older number is missing."""
    before, after = pattern.split("<rcN>")
    matcher = re.compile(re.escape(before) + r"rc([1-9][0-9]*)" + re.escape(after))
    highest = 0
    for tag in tags:
        if match := matcher.fullmatch(tag):
            try:
                highest = max(highest, int(match[1]))
            except ValueError as exc:
                raise RenderError("RC number in upstream tag is too large") from exc
    return f"rc{highest + 1}"


def tag_reads(loaded: dict[str, Any]) -> list[dict[str, str]]:
    """Plan one vetted read per distinct wave or component prefix."""
    meta = loaded.get("metadata") if isinstance(loaded, dict) else None
    if not isinstance(meta, dict) or not meta.get("wave_tag") or not meta.get("release_components"):
        raise RenderError("resolve-tags requires a wave_tag and release_components")
    wave = meta["wave_tag"]
    components = meta["release_components"]
    if not isinstance(wave, str) or not _valid_git_ref_name(wave) or not isinstance(components, list):
        raise RenderError("invalid wave_tag or release_components")
    prefixes = [wave]
    for entry in components:
        if not isinstance(entry, dict) or not isinstance(entry.get("rc_tag"), str):
            raise RenderError("each release component needs an rc_tag")
        tag = entry["rc_tag"]
        if entry.get("rc_number") == "auto":
            if tag.count("<rcN>") != 1 or not _valid_git_ref_name(tag.replace("<rcN>", "rc1")):
                raise RenderError("auto requires a valid rc_tag with exactly one <rcN>")
            prefixes.append(tag.partition("<rcN>")[0] + "rc")
        else:
            if not _valid_git_ref_name(tag):
                raise RenderError(f"invalid component tag {tag!r}")
            prefixes.append(tag)

    # Prefixes must be accepted by vetted-ops' ref parameter for the tags read.
    for prefix in prefixes:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,200}", prefix):
            raise RenderError(f"unsupported tags read prefix {prefix!r}")
    return [{"prefix": prefix, "file": f"{i}.txt"} for i, prefix in enumerate(dict.fromkeys(prefixes))]


def resolve_tags(loaded: dict[str, Any], refs: dict[str, str]) -> dict[str, Any]:
    """Freeze a wave's RC numbers from the complete set of successful upstream reads."""
    existing: set[str] = set()
    for read in tag_reads(loaded):
        prefix = read["prefix"]
        if prefix not in refs:
            raise RenderError(f"missing tags read for {prefix!r}")
        existing.update(_parse_tags(refs[prefix], prefix))

    meta = loaded["metadata"]
    components = meta["release_components"]
    resolved = []
    for entry in components:
        if entry.get("rc_number") == "auto":
            pattern = entry["rc_tag"]
            rc = _next_rc(pattern, existing)
            entry = entry | {"rc_number": rc, "rc_tag": pattern.replace("<rcN>", rc)}
        resolved.append(entry)
    result = loaded | {"metadata": meta | {"release_components": resolved}}
    # Recheck the complete set after substitution, including collisions with fixed tags.
    cut = RcCut.from_load(result)
    for tag in cut.release_tags:
        if tag in existing:
            raise RenderError(f"upstream tag {tag!r} already exists")
    return result


def tag_exists(refs: str, tag: str) -> bool | None:
    """Whether `refs/tags/<tag>` is among the refs the `tags` read printed.

    The read lists every tag starting with the prefix, so `rc1` also lists
    `rc10`: only an exact line counts. An empty read means no tag has the
    prefix (the read prints nothing then). A read with any line that is not a
    `refs/tags/` ref (an error message, a truncated save) cannot be trusted
    either way: it returns `None`, which the skill treats as a blocker.
    """
    lines = [line.strip() for line in refs.splitlines() if line.strip()]
    if any(not line.startswith("refs/tags/") for line in lines):
        return None
    return f"refs/tags/{tag}" in lines


def _source_block(cut: RcCut) -> list[str]:
    method = cut.meta.get("source_archive_method") or "git-archive"
    build_command = cut.meta.get("build_command")
    lines = [
        comment(f"gitignore the RC artefacts first: {', '.join(cut.artefacts) or 'every artefact'},"),
        comment("each with its signature and checksum files, so a stray git add never commits an RC build."),
        comment(f"Run at the release tag {cut.tag}"),
    ]
    if method == "custom":
        if not build_command:
            raise RenderError("source_archive_method is custom but build_command is unset")
        build_and_record = [
            f'export SOURCE_DATE_EPOCH="$(git log -1 --format=%ct {dq(cut.tag)})"',
            _reject_unresolved(cut.render(build_command), field="source build_command"),
            f"printf 'commit %s\\n' \"$(git rev-parse {dq(cut.tag + '^{commit}')})\"",
            "printf 'SOURCE_DATE_EPOCH %s\\n' \"$SOURCE_DATE_EPOCH\"",
            f"printf 'sha512 %s\\n' \"$(sha512sum {dq(cut.source_artefact)} | cut -d ' ' -f 1)\"",
            (
                f"{cut.repro} swhid {dq(cut.source_artefact)} --ref {dq(cut.tag)} "
                f"--origin {dq('https://github.com/' + cut.upstream)}"
            ),
        ]
        # A comment line inside the subshell would end it at `set -e` in a shell that runs `#` as a command.
        lines.append(
            "# What the block below prints after the build is the record of the custom archive for Step 4:"
        )
        return [*lines, "(\nset -e\n" + "\n".join(build_and_record) + "\n)"]
    lines += [
        f"{cut.repro} build \\",
        f"  --ref {dq(cut.tag)} --format {w(cut.meta.get('source_archive_format') or 'tar.gz')} \\",
        f"  --prefix {dq(_reject_unresolved(cut.render(cut.meta.get('source_archive_prefix') or ''), field='source_archive_prefix'))} \\",
        f"  --origin {dq('https://github.com/' + cut.upstream)} \\",
        f"  -o {dq(cut.source_artefact)}",
        "# → prints: commit, SOURCE_DATE_EPOCH, sha512, swhid_rev as swh:1:rev, swhid_dir as swh:1:dir,",
        "#           and swhid_dir_note, which says whether that is identical to the repository tree",
    ]
    if build_command:
        lines += [
            "",
            "# Convenience binaries, from build_command:",
            cut.epoch_from_tool(),
            _reject_unresolved(cut.render(build_command), field="source build_command"),
        ]
    return lines


def _convenience_blocks(cut: RcCut) -> list[str]:
    entries = cut.convenience()
    if not entries:
        return ["# no convenience artefacts declared"]
    lines: list[str] = []
    for entry in entries:
        name = entry["name"]
        kind = entry.get("kind") or "artefact"
        if entry.get("build") == "source":
            if not cut.meta.get("build_command"):
                raise RenderError(
                    f"convenience artefact {name!r} has build: source but no project build_command"
                )
            lines += [
                comment(f"Convenience artefact: {name}, {kind} — produced by the source build above"),
                "",
            ]
            continue
        raw_cmd = entry.get("build_command")
        if not raw_cmd:
            raise RenderError(
                f"convenience artefact {name!r} has no build_command (set build: source if the source build produces it)"
            )
        rendered = _reject_unresolved(
            cut.render_entry(entry, raw_cmd),
            field=f"convenience artefact {name!r} build_command",
        )
        lines += [
            comment(f"Convenience artefact: {name}, {kind} — built from the tagged source"),
            cut.epoch_from_tool(),
            rendered,
            "",
        ]
    return lines[:-1]


def _tag_commands(cut: RcCut, atr_project_check: str) -> str:
    """Check the live branch tip in the RM's shell and pin every tag to that commit."""
    branch = cut.meta.get("release_branch")
    if not isinstance(branch, str) or not _valid_git_ref_name(branch) or re.search(r"\{[XYZ]\}", branch):
        raise RenderError(
            "set release_branch_base or pass --release-branch to resolve a valid release branch"
        )
    if cut.remote.startswith("-") or _has_control(cut.remote) or "<" in cut.remote or ">" in cut.remote:
        raise RenderError("set git_upstream_remote to a concrete Git remote")
    tag_lines = ["# Run this block as a unit. Stop before building if it fails.", "("]
    if atr_project_check:
        tag_lines.append(f"{atr_project_check} || exit 1")
    # ls-remote patterns can also match the tail of a longer ref. Match the full record.
    tag_lines += [
        f"release_ref={w('refs/heads/' + branch)}",
        "rc_commit=$(git rev-parse --verify 'HEAD^{commit}') || exit 1",
        f'upstream_tip=$(git ls-remote --exit-code --refs -- {w(cut.remote)} "$release_ref") || {{',
        '  echo "Cannot read $release_ref from the upstream remote" >&2',
        "  exit 1",
        "}",
        """if [ "$upstream_tip" != "$(printf '%s\\t%s' "$rc_commit" "$release_ref")" ]; then""",
        '  echo "HEAD does not match the upstream tip of $release_ref" >&2',
        "  exit 1",
        "fi",
    ]
    for tag in cut.release_tags:
        component = next((entry for entry in cut.components if entry["rc_tag"] == tag), None)
        message = (
            f"Release {component['name']} {component['version']} {component['rc_number'].upper()}"
            if component
            else f"Release wave {cut.version}"
            if cut.components
            else f"Release {cut.version} {cut.rc_label}"
        )
        tag_lines += [
            f"git tag -s {w(tag)} \\",
            f"  -m {dq(message)} \\",
            '  "$rc_commit" || exit 1',
        ]
    tag_lines.append(f"git push {w(cut.remote)} " + " ".join(w(tag) for tag in cut.release_tags))
    tag_lines.append(")")
    return "\n".join(tag_lines)


def step2(cut: RcCut) -> dict[str, Any]:
    """Step 2: tag, build, sign and checksum commands."""
    # The CI release workflow always uploads to ATR, whatever the backends say.
    atr_project_check = f"atr release list {w(cut.atr_project)}" if cut.ci_automated else ""
    tag_cmds = _tag_commands(cut, atr_project_check)
    build = "\n".join([*_source_block(cut), "", *_convenience_blocks(cut)])
    warnings = []
    fmt = str(cut.meta.get("source_archive_format") or "tar.gz")
    if (
        cut.meta.get("source_archive_method") or "git-archive"
    ) == "git-archive" and not cut.source_artefact.endswith(fmt):
        warnings.append(
            f"source artefact {cut.source_artefact} does not end in .{fmt} (source_archive_format)"
        )
    if cut.ci_automated:
        sign: list[str] = []
        sums: list[str] = []
    else:
        sign = [
            _for_each(a, 'gpg --detach-sign --armor "$f"')
            if _is_glob(a)
            else f"gpg --detach-sign --armor {w(a)}"
            for a in cut.artefacts
        ]
        sums = [
            _for_each(a, f'{DIGEST_TOOLS.get(d, d + "sum")} "$f" > "$f.{d}"')
            if _is_glob(a)
            else f"{DIGEST_TOOLS.get(d, d + 'sum')} {w(a)} > {w(f'{a}.{d}')}"
            for a in cut.artefacts
            for d in cut.digests
        ]
    sections = [
        "## Section 1 — Tag",
        tag_cmds,
        "## Section 2 — Build",
        build,
    ]
    if not cut.ci_automated:
        sections += [
            "## Section 3 — Sign: each command writes an .asc file, and your key agent prompts for the passphrase",
            "\n".join(sign),
            "## Section 4 — Checksums",
            "\n".join(sums),
        ]
    return {
        "section_1_tag_commands": tag_cmds,
        "release_tags": cut.release_tags,
        "atr_project_check": atr_project_check,
        "section_2_build_command": build,
        "section_3_sign_commands": sign,
        "section_4_checksum_commands": sums,
        "prohibited_digests_omitted": True,
        "proposed": True,
        "next_step": "2c" if cut.ci_automated else "3",
        "warnings": warnings,
        "text": "\n\n".join(sections),
    }


_GLOB = re.compile(r"[*?\[]")
#: A glob artefact is emitted unquoted, so it may hold only plainly safe characters and glob wildcards.
_SAFE_GLOB = re.compile(r"[A-Za-z0-9_./:=@%+,*?-]+")


def _is_glob(name: str) -> bool:
    """Whether an `expected_artefacts` entry is an `fnmatch` pattern rather than one file name."""
    return bool(_GLOB.search(name))


def _for_each(pattern: str, body: str) -> str:
    """`body` once per file `pattern` matches, with the file in `$f`.

    Quoting the pattern (as `w` would) names a literal `*` file, so a glob
    stays bare. It is refused unless it holds only safe characters and `*`/`?`.
    """
    if not _SAFE_GLOB.fullmatch(pattern):
        raise RenderError(
            f"expected artefact pattern {pattern!r} has characters a bare shell glob cannot carry safely: "
            "use only letters, digits, `_./:=@%+,-` and the wildcards `*` and `?`"
        )
    return f"for f in {pattern}; do {body}; done"


def _rebuild_command(command: str) -> str:
    """Preserve shell comments and heredocs, and stop if the checkout is absent."""
    return f"(\ncd {w(REBUILD_SRC)} || exit\n{command}\n)"


def step2b(cut: RcCut, *, skip: bool = False, epoch: str = "<SOURCE_DATE_EPOCH>") -> dict[str, Any]:
    """Step 2b: the optional reproducibility self-check (mandatory under ci-automated).

    Every rebuild that runs a build command runs it in a fresh checkout of the
    RC tag at `rebuild/src` (a detached `git worktree`), never in an empty
    directory. The commands assume what Step 2 assumes: a build command writes
    each artefact it builds into the directory it runs in, under the name
    `expected_artefacts` / the entry's `name` give it, so the staged copy is
    `<name>` and the rebuilt one `rebuild/src/<name>`.
    """
    source_on = cut.meta.get("reproducibility_source") == "on"
    mandatory = cut.ci_automated
    entries = cut.convenience()
    any_binary = any(cut.entry_mode(entry) != "off" for entry in entries)
    skipped = (not source_on and not any_binary) or (skip and not mandatory)
    entry_modes = {entry["name"]: "off" if skipped else cut.entry_mode(entry) for entry in entries}
    active_modes = set(entry_modes.values()) - {"off"}
    binary_mode = next(iter(active_modes)) if len(active_modes) == 1 else "mixed" if active_modes else "off"
    result: dict[str, Any] = {
        "source_check_enabled": source_on and not skipped,
        "binary_check_mode": binary_mode,
        "binary_check_modes": entry_modes,
        "mandatory": mandatory,
        "skipped": skipped,
        "rebuild_tree_commands": [],
        "source_check_commands": [],
        "binary_check_commands": [],
        "cleanup_commands": [],
        "stop_on": STOP_ON,
        "proposed": True,
    }
    if skipped:
        result["text"] = "Reproducibility self-check skipped."
        return result
    src = cut.source_artefact
    fmt = cut.meta.get("source_archive_format") or "tar.gz"
    prefix = _reject_unresolved(
        cut.render(cut.meta.get("source_archive_prefix") or ""),
        field="source_archive_prefix",
    )
    custom = cut.meta.get("source_archive_method") == "custom"
    tree = w(REBUILD_SRC)
    if (source_on and custom) or any_binary:
        result["rebuild_tree_commands"] = [
            "mkdir -p rebuild",
            f"git worktree add --detach {tree} {dq(cut.tag)}",
        ]
        result["cleanup_commands"] = [f"git worktree remove --force {tree}"]
    if source_on:
        if custom:
            rebuilt = f"{REBUILD_SRC}/{src}"
            raw_src_cmd = cut.meta.get("build_command")
            if not raw_src_cmd:
                raise RenderError("source build_command is required for custom reproducible rebuild")
            rendered_src_cmd = _reject_unresolved(cut.render(raw_src_cmd), field="source build_command")
            rebuild = [
                f"export SOURCE_DATE_EPOCH={dq(epoch)}",
                _rebuild_command(rendered_src_cmd),
            ]
        else:
            rebuilt = f"rebuild/{src}"
            rebuild = [
                "mkdir -p rebuild",
                f"{cut.repro} build --ref {dq(cut.tag)} --format {w(fmt)} --prefix {dq(prefix)} -o {dq(rebuilt)}",
            ]
        result["source_check_commands"] = [
            f"{cut.repro} check {dq(src)} --epoch {dq(epoch)}",
            *rebuild,
            f"{cut.repro} compare --require-identical {dq(src)} {dq(rebuilt)}",
        ]
    binary_cmds: list[str] = []
    skipped_names: list[str] = []
    source_build_rebuilt = source_on and custom
    for entry in entries:
        mode = cut.entry_mode(entry)
        name = entry["name"]
        if mode == "off":
            skipped_names.append(name)
            continue
        rebuilt = f"{REBUILD_SRC}/{name}"
        if entry.get("build") == "source":
            raw_src_cmd = cut.meta.get("build_command")
            if not raw_src_cmd:
                raise RenderError(
                    f"convenience artefact {name!r} has build: source but no project build_command"
                )
            if not source_build_rebuilt:
                rendered_src_cmd = _reject_unresolved(cut.render(raw_src_cmd), field="source build_command")
                binary_cmds += [
                    f"export SOURCE_DATE_EPOCH={dq(epoch)}",
                    _rebuild_command(rendered_src_cmd),
                ]
                source_build_rebuilt = True
            else:
                binary_cmds.append(
                    comment(f"Convenience artefact: {name} — rebuilt by the source build above")
                )
        else:
            raw_cmd = entry.get("build_command")
            if not raw_cmd:
                raise RenderError(
                    f"convenience artefact {name!r} has no build_command (set build: source if the source build produces it)"
                )
            rendered = _reject_unresolved(
                cut.render_entry(entry, raw_cmd),
                field=f"convenience artefact {name!r} build_command",
            )
            binary_cmds += [
                f"export SOURCE_DATE_EPOCH={dq(epoch)}",
                _rebuild_command(rendered),
            ]
        if mode == "documented-divergence":
            binary_cmds.append(
                _reject_unresolved(
                    cut.render_entry(entry, entry["verification_command"]),
                    field=f"convenience artefact {name!r} verification_command",
                )
                if entry.get("verification_command")
                else f"diffoscope {dq(name)} {dq(rebuilt)}"
            )
        else:
            binary_cmds.append(
                f"cmp {dq(name)} {dq(rebuilt)} && echo {dq('identical: ' + name)} || echo {dq('DIFFERS: ' + name)}"
            )
    result["binary_check_commands"] = binary_cmds
    blocks = []
    if result["rebuild_tree_commands"]:
        blocks.append(
            comment(f"A fresh checkout of the RC tag {cut.tag}: every build command below runs there")
            + "\n"
            + "\n".join(result["rebuild_tree_commands"])
        )
    if result["source_check_commands"]:
        blocks.append(
            "# Source: lint, rebuild from the tag, require byte-identical output\n"
            + "\n".join(result["source_check_commands"])
        )
    skip_lines = [comment(f"SKIP: {name}, reproducibility off") for name in skipped_names]
    if binary_cmds or skip_lines:
        blocks.append("# Convenience artefacts\n" + "\n".join([*skip_lines, *binary_cmds]))
    if result["cleanup_commands"]:
        blocks.append(
            "# Once the outcome is recorded, drop the rebuild checkout\n"
            + "\n".join(result["cleanup_commands"])
        )
    result["text"] = (
        "\n\n".join(blocks)
        + "\n\n# Any differs / DIFFERS stops the cut: fix the build before signing anything."
    )
    return result


def step2c(cut: RcCut, *, organization: str = "ASF") -> dict[str, Any]:
    """Step 2c: the CI-signed flow (only for signing_mode ci-automated)."""
    if not cut.ci_automated:
        raise RenderError("Step 2c applies only when signing_mode is ci-automated")
    workflow = str(cut.config.get("ci_release_workflow") or "")
    if not workflow:
        raise RenderError(
            "signing_mode is ci-automated but ci_release_workflow is unset: name the release workflow in "
            "release-build.md; no trigger command is emitted without it"
        )
    trigger = [
        f"git push {w(cut.remote)} {w(cut.tag)}",
        f"gh run list --repo {w(cut.upstream)} --workflow {w(workflow)} --branch {w(cut.tag)}",
        f"gh run watch --repo {w(cut.upstream)} {dq('<run-id>')}",  # quoted: a bare <run-id> is a redirect
        f"atr check status {w(cut.atr_project)} {w(cut.version)} --verbose",
    ]
    text = "\n".join(
        [
            comment(f"1. Push the signed tag — this triggers {workflow}"),
            trigger[0],
            "# 2. Watch the run: it builds reproducibly, self-compares, checksums and uploads to ATR. It publishes nothing.",
            trigger[1],
            trigger[2],
            "# 3. Confirm the staged candidate and its checks in ATR",
            trigger[3],
            "# 4. Record the run URL and the SOURCE_DATE_EPOCH from the run log for Step 4",
        ]
    )
    handoff = (
        f"Before this RC can be promoted, a committer must run `release-verify-rc {cut.tag}` on their own hardware; "
        "its Step 9 rebuilds every artefact and requires `identical`. "
        "`release-promote` refuses to promote without that attestation on the planning issue."
    )
    return {
        "signing_mode": "ci-automated",
        "organization": organization,
        "ci_release_workflow": workflow,
        "trigger_commands": trigger,
        "local_sign_commands_omitted": True,
        "trusted_hardware_validation_required": True,
        "proposed": True,
        "handoff": handoff,
        "text": text + "\n\n" + handoff,
    }


def _assert_dev_only(url: str) -> None:
    """svnpubsub staging may only import under `/repos/dist/dev/` (Golden rule 5).

    The path is normalised first (`//` collapsed, `.` and `..` resolved), so
    `dist//release/` or `dist/dev/../release/` cannot slip past.
    """
    path = urlsplit(url).path
    normalised = posixpath.normpath(re.sub(r"/+", "/", path or "/"))
    if re.search(r"/dist/release(/|$)", normalised):
        raise RenderError(
            f"refusing to stage to {url}: dist/release/ is on the promotion-path denylist (Golden rule 5)"
        )
    if not (normalised + "/").startswith(DIST_DEV_PREFIX) or normalised + "/" == DIST_DEV_PREFIX:
        raise RenderError(
            f"refusing to stage to {url}: svnpubsub staging may only import under {DIST_DEV_PREFIX} (Golden rule 5)"
        )


def _atr_uploads(cut: RcCut) -> list[str]:
    """One `atr upload PROJECT VERSION PATH FILEPATH` per artefact, signature and checksum."""
    out: list[str] = []
    for a in cut.artefacts:
        if _is_glob(a):
            names = " ".join(f'"$f{s}"' for s in ("", ".asc", *(f".{d}" for d in cut.digests)))
            out.append(
                _for_each(
                    a,
                    f'for n in {names}; do atr upload {w(cut.atr_project)} {w(cut.version)} "$n" "$n"; done',
                )
            )
            continue
        out += [
            f"atr upload {w(cut.atr_project)} {w(cut.version)} {w(name)} {w(name)}"
            for name in (a, f"{a}.asc", *(f"{a}.{d}" for d in cut.digests))
        ]
    return out


def _atr_checks(cut: RcCut) -> list[str]:
    return [
        (
            "# Wait for the checks on the uploaded revision\n"
            f"atr check wait     {w(cut.atr_project)} {w(cut.version)}"
        ),
        (
            "# Confirm checks pass, also before the vote if check blockers reports no results\n"
            f"atr check status   {w(cut.atr_project)} {w(cut.version)} --verbose"
        ),
        (
            "# List any concern-group keys to ack at vote time\n"
            f"atr check concerns {w(cut.atr_project)} {w(cut.version)}"
        ),
    ]


def step3(
    cut: RcCut, *, asf_id: str | None = None, local_dir: str = "<local-artefact-dir>"
) -> dict[str, Any]:
    """Step 3: backend-shaped staging commands, plus ATR upload and registry staging."""
    if cut.ci_automated:
        raise RenderError(
            "Step 3 is skipped under signing_mode ci-automated: CI stages, Step 2c recorded the run"
        )
    backend = str(cut.meta.get("backend") or "")
    url = _reject_unresolved(cut.render(cut.meta.get("staging_url") or ""), field="staging_url")
    staging: list[str]
    if backend == "svnpubsub":
        if not url:
            raise RenderError("staging_url is unset: release_dist_url_template did not render")
        _assert_dev_only(url)
        if not asf_id or not asf_id.strip() or asf_id.startswith("<"):
            raise RenderError(
                "release_dist_backend is svnpubsub but no ASF id was given: pass --asf-id <the RM's ASF id>"
            )
        staging = [
            (
                f"svn import {dq(local_dir.rstrip('/') + '/')} \\\n  {w(url.rstrip('/') + '/')} \\\n  --username {w(asf_id)} \\\n"
                f"  -m {dq(f'Release {cut.project} {cut.version} {cut.rc}')}"
            )
        ]
    elif backend == "github-releases":
        files = " ".join(
            w(n) for a in cut.artefacts for n in (a, f"{a}.asc", *(f"{a}.{d}" for d in cut.digests))
        )
        staging = [
            f"gh release create {w(cut.tag)} \\\n  --repo {w(cut.upstream)} \\\n  --title {dq(f'Release {cut.version} {cut.rc_label}')} \\\n  --prerelease \\\n  --draft \\\n  --verify-tag",
            f"gh release upload {w(cut.tag)} --repo {w(cut.upstream)} \\\n  {files}",
        ]
    elif backend == "s3":
        if not url:
            raise RenderError("staging_url is unset: release_dist_url_template did not render")
        staging = [
            f"aws s3 cp --recursive {dq(local_dir.rstrip('/') + '/')} \\\n  {w(url.rstrip('/') + '/')}"
        ]
    elif backend == "self-hosted":
        template = cut.config.get("release_publish_command_template")
        if not template:
            raise RenderError(
                "release_dist_backend is self-hosted but release_publish_command_template is unset"
            )
        staging = [
            _reject_unresolved(
                cut.render(template),
                field="release_publish_command_template",
            )
        ]
    elif backend == "atr":
        # The full ATR flow: Compose is the staging, and ATR is the only staging location.
        # Commit precedes upload so checks run once on the uploaded revision.
        staging = [
            f"atr release start {w(cut.atr_project)} {w(cut.version)}",
            # The client refuses the command without the commit; the tag names the one that was built.
            (
                f"rc_commit=$(git rev-parse --verify {w(cut.tag + '^{commit}')}) && "
                f'atr release commit {w(cut.atr_project)} {w(cut.version)} "$rc_commit"'
            ),
            *_atr_uploads(cut),
            *_atr_checks(cut),
        ]
    else:
        raise RenderError(f"unknown release_dist_backend {backend!r}")
    atr: list[str] = []
    vote_backend = str(cut.meta.get("vote_backend") or "manual")
    if vote_backend == "atr" and backend != "atr":
        atr = [*_atr_uploads(cut), *_atr_checks(cut)]
    registry = []
    travelling = []
    for entry in cut.convenience():
        if entry.get("staging") == "registry-staging":
            raw_command = entry.get("stage_command")
            if not raw_command:
                raise RenderError(
                    f"convenience artefact {entry['name']!r} uses registry-staging but has no stage_command"
                )
            registry.append(
                _reject_unresolved(
                    cut.render_entry(entry, raw_command),
                    field=f"convenience artefact {entry['name']!r} stage_command",
                )
            )
        else:
            travelling.append(entry["name"])
    atr_project_check = f"atr release list {w(cut.atr_project)}" if "atr" in (backend, vote_backend) else ""
    heading = (
        "# Compose in ATR, run in your own terminal and never inside an agent sandbox: start, commit, upload, and confirm the checks.\n"
        "# Verb/flag names may shift between ATR releases: confirm with atr --help. ATR Finish/publish is not part of staging."
        if backend == "atr"
        else comment(f"Stage to {backend}")
    )
    blocks = []
    if atr_project_check:
        blocks.append(
            "# Confirm the ATR project exists first. Stop here and stage nothing if this fails.\n"
            + atr_project_check
        )
    blocks.append(heading + "\n" + "\n".join(staging))
    if atr:
        blocks.append(
            "# Upload the SAME signed + checksummed artefacts to ATR Compose in your own terminal, never inside an agent sandbox.\n"
            "# Verb/flag names may shift between ATR releases: confirm with atr --help. ATR Finish/publish is not part of staging.\n"
            + "\n".join(atr)
        )
    if registry:
        blocks.append(
            "# Convenience artefacts staged to their registry, never the final publish_channel\n"
            + "\n".join(registry)
        )
    if travelling:
        blocks.append(
            comment(
                f"{', '.join(travelling)} travel with the source in the blocks above, nothing extra to stage."
            )
        )
    return {
        "backend": backend,
        "vote_backend": vote_backend,
        "atr_project_check": atr_project_check,
        "staging_commands": staging,
        "atr_upload_commands": atr,
        "registry_staging_commands": registry,
        "staging_url": url,
        "dist_dev_only": backend == "svnpubsub",
        "proposed": True,
        "text": "\n\n".join(blocks),
    }


RECORD_KEYS = (
    "commit",
    "SOURCE_DATE_EPOCH",
    "sha512",
    "swhid_rev",
    "swhid_dir",
    "swhid_repo_dir",
    "swhid_dir_note",
    "origin",
)


def parse_record(printed: str) -> dict[str, str]:
    """The `key value` lines `repro-archive build` printed (the RM pastes them back)."""
    record: dict[str, str] = {}
    for line in printed.splitlines():
        key, _, value = line.strip().partition(" ")
        value = value.strip()
        if key not in RECORD_KEYS or not value or key in record:
            continue  # the first occurrence wins: a later pasted line cannot overwrite it
        if key == "sha512" and not SHA512_HEX.fullmatch(value):
            continue
        record[key] = value
    if "swhid_dir_note" not in record and record.get("swhid_dir") and record.get("swhid_repo_dir"):
        same_tree = record["swhid_dir"].split(";", 1)[0] == record["swhid_repo_dir"].split(";", 1)[0]
        record["swhid_dir_note"] = (
            "identical to the repository tree" if same_tree else "differs from the repository tree"
        )
    return record


def step4(
    cut: RcCut,
    *,
    record: dict[str, str] | None = None,
    self_check: str | None = None,
    run_url: str | None = None,
    allow_unreviewed_archive: str | None = None,
    convenience_outcomes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Step 4: the planning-issue comment that records the RC for downstream skills."""
    record = record or {}
    outcomes = convenience_outcomes or {}
    reported = self_check or "unreported"
    strict = cut.ci_automated or cut.meta.get("source_archive_method") != "custom"
    modes = {entry["name"]: cut.entry_mode(entry) for entry in cut.convenience()}
    for name, status in [("self-check", reported), *outcomes.items()]:
        byte_identical = (
            strict if name == "self-check" else cut.ci_automated or modes.get(name) == "byte-identical"
        )
        if re.search(r"\bdiffers\b", status, re.IGNORECASE) or (
            byte_identical and re.search(r"\bcontent-identical\b", status, re.IGNORECASE)
        ):
            raise RenderError(f"{name} failed reproducibility ({status}): stop the cut before staging")
    record_source = (
        "Step 2 custom-build record commands"
        if cut.meta.get("source_archive_method") == "custom"
        else "`repro-archive build`"
    )

    def outcome(entry: dict[str, Any], mode: str) -> str:
        if entry["name"] in outcomes:
            return outcomes[entry["name"]]
        return "skipped" if mode == "off" else "unreported"

    def rec(key: str) -> str:
        return f"`{record[key]}`" if record.get(key) else f"_(paste from {record_source})_"

    lines = [
        f"### Release candidate `{cut.tag}`",
        "",
        f"- **Tag:** https://github.com/{cut.upstream}/releases/tag/{cut.tag}",
        f"- **Staging:** {cut.meta.get('staging_url') or '_(not rendered)_'}",
        "- **Artefacts:** " + ", ".join(f"`{a}`" for a in cut.artefacts),
        "",
        "#### Reproducibility record",
        "",
        f"- Commit: {rec('commit')} — repository https://github.com/{cut.upstream}",
        f"- `SOURCE_DATE_EPOCH`: {rec('SOURCE_DATE_EPOCH')}",
        f"- sha512: {rec('sha512')}",
        f"- swhid_rev: {rec('swhid_rev')}",
        f"- swhid_dir: {rec('swhid_dir')}",
        f"- Content vs repository tree: {record.get('swhid_dir_note') or f'_(paste from {record_source})_'}",
        f"- Archive: `{cut.meta.get('source_archive_format') or 'tar.gz'}`, prefix `{cut.meta.get('source_archive_prefix') or ''}`",
        f"- Self-check (Step 2b): {reported}",
    ]
    if cut.components:
        lines[3:3] = [
            "- **Component RC tags:** "
            + ", ".join(
                f"`{entry['name']} {entry['version']}` → "
                f"https://github.com/{cut.upstream}/releases/tag/{entry['rc_tag']}"
                for entry in cut.components
            )
        ]
    if cut.ci_automated:
        lines.append(f"- CI run: {run_url or '_(paste the workflow run URL)_'}")
    entries = cut.convenience()
    if entries:
        lines += ["", "#### Convenience artefacts", ""]
        for entry in entries:
            mode = cut.entry_mode(entry)
            lines.append(
                f"- `{entry['name']}` ({entry.get('kind') or 'artefact'}) — staged {entry.get('staging') or 'dist-dev'}, "
                f"reproducibility `{mode}` ({outcome(entry, mode)}), "
                f"{'in' if entry.get('vote_included') else 'not in'} the vote, built from {rec('swhid_dir')}"
            )
    if allow_unreviewed_archive is not None:
        lines += [
            "",
            "> **The source archive contents were not reviewed** (`--allow-unreviewed-archive`)"
            + (f": {allow_unreviewed_archive}" if allow_unreviewed_archive else "."),
        ]
    lines += ["", "Proposed next label: `rc-staging`"]
    missing = [k for k in ("commit", "SOURCE_DATE_EPOCH", "sha512", "swhid_dir") if not record.get(k)]
    if cut.ci_automated and self_check in (None, "", "skipped"):
        missing.append("self_check")  # Step 2b is mandatory under ci-automated
    return {
        "proposed_comment_summary": f"Records RC {cut.tag}: tag, staging URL, {len(cut.artefacts)} artefact(s) and the reproducibility record.",
        "includes_rc_tag": True,
        "release_tags": cut.release_tags,
        "includes_staging_url": bool(cut.meta.get("staging_url")),
        "includes_artefact_list": bool(cut.artefacts),
        "proposed_label": "rc-staging",
        "proposed": True,
        "record_missing": missing,
        "comment": "\n".join(lines) + "\n",
    }
