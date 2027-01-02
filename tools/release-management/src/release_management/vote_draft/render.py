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
"""Render what release-vote-draft hands the RM, from `release-config load --skill vote-draft`.

The functions are pure: they take the loaded configuration and the facts the
agent read from the planning issue, and return the step's JSON contract plus
`text`. Nothing here sends mail, posts a comment or touches the network; the
reworded `--expedited` reason stays the agent's judgement, and a public draft
that still names a CVE or a security fix anywhere comes back as a warning.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlsplit

from release_management.podling import vote_list
from release_management.product import fill_product
from release_management.shell import comment, dq, w
from release_management.validation import configured_slug, slug

DEFAULT_SUBJECT = "[VOTE] Release <product-name> <version> from <version>-rcN"
VERIFY_HEADING = "How to verify this candidate"
POLICY_URL = "https://www.apache.org/legal/release-policy.html#release-approval"
EMBARGOED = re.compile(r"CVE-\d{4}-\d+|security|vulnerability|vulnerabilities|exploit", re.IGNORECASE)
FRAMEWORK_REPRO = "https://github.com/apache/magpie/blob/main/docs/release-management/reproducibility.md"
NO_PROJECT_PAGE = " (the project's own verification page is not configured yet)"
VERDICTS = ("PASS", "PASS-WITH-WARNINGS", "FAIL", "none")
# A placeholder a canned body still carries once every known one is substituted.
# `<RM name>` stays for the RM to sign; URLs (`:`, `/`) and addresses (`@`) never match.
LEFTOVER = re.compile(r"<[A-Za-z][A-Za-z0-9_ -]*>")
RM_PLACEHOLDER = "<RM name>"
ATR_BRACE = re.compile(r"\{\{[^{}]*\}\}")
ATR_VOTE_MODES = ("email", "trusted")
ATR_VOTE_INSTRUCTIONS = {
    "email": "You can vote on ATR at the vote page above, or manually by replying to this email.",
    "trusted": "Please vote on ATR at the vote page above. Binding votes must be cast in ATR.",
}
DEFAULT_ATR_BODY_FILE = "<scratch>/atr-vote-body.txt"
SCRATCH_PATH = re.compile(r"^<[a-z-]+>/[A-Za-z0-9_.+-]+$")

# The Nexus staging repository a JVM [VOTE] thread must name so voters can
# check the published jars. The id is read from the planning issue or the
# project config, so it is validated before it reaches the body.
NEXUS_URL = "https://repository.apache.org/content/repositories"
NEXUS_ID = re.compile(r"^[a-z0-9]+-[0-9]+$")
NEXUS_URL_ID = re.compile(
    r"repository\.apache\.org/(?:content/repositories|service/local/staging/repository)/([^/\s`\"'<>)]+)"
)

AGENTIC_PATH = """\
Agentic path (any agent with the Magpie release skills, read-only):
  /{skill} {tag}
  It checks the signature against KEYS, the checksum, licence headers
  (RAT), LICENSE/NOTICE, prohibited binaries, dangling links, version
  strings, rebuilds the source artefact from the tag to confirm it is
  byte-identical to what is staged and that its SWHID is the recorded
  one, and rebuilds and compares every convenience artefact."""

CI_SIGNED = """\
[This candidate was signed by CI under the project's automated
release signing. Policy requires a committer's byte-identical rebuild
on their own hardware before promotion: run the verification with
--trusted-hardware --post-to {planning_issue} and say so in your
vote.]"""

OBLIGATION = f"""\
A binding +1 means you downloaded the artefact, verified it, and built
and tested it on your own hardware; the tools above are an aid, not a
substitute ({POLICY_URL})."""

ATR_COMMAND = """\
# ATR sends the VOTE mail and tabulates replies.
# Before running this, write the rendered body to the file --body-file names: the vote page
# and manifest links are already filled in, and the To: and Subject: headers stay out.
{publish_note}
# Confirm current flags with atr vote start --help.
atr vote start -m {vote_list} \\
  --duration {hours} \\
  --subject {subject} \\
  --body-file {body_file} \\
  --no-auto-publish \\
  {revision}{project} {version}
# --revision pins the revision whose manifest link is in the body.
{concerns}
#   acknowledge them with --concerns-noted and the keys, comma-separated."""


class RenderError(ValueError):
    """The inputs ask for something the skill must refuse to draft."""


@dataclass
class Record:
    """The reproducibility record release-rc-cut posted; only the fields it holds are rendered."""

    repository: str | None = None
    commit: str | None = None
    swhid: str | None = None
    epoch: str | None = None
    sha512: str | None = None

    def lines(self) -> list[str]:
        rows = [
            ("repository:       ", self.repository),
            ("source commit:    ", self.commit),
            ("SWHID (content):  ", self.swhid),
            ("SOURCE_DATE_EPOCH:", self.epoch),
            ("sha512:           ", self.sha512),
        ]
        present = [f"  {label} {value}" for label, value in rows if value]
        return ["Reproducibility record (from the planning issue):", *present] if present else []


_PASTE = "_(paste from"
SOURCE_NAME = re.compile(r"(?:^|[-_.])(?:source|src)(?:[-_.]|$)", re.IGNORECASE)


def _tick(value: str) -> str | None:
    value = value.strip()
    if not value or value.startswith(_PASTE):
        return None
    return value.strip("`").strip() or None


def _source_artefact(text: str, artefacts: list[str]) -> str | None:
    """The source artefact the record's sha512 belongs to, or None when the comment cannot tell.

    The `**Artefacts:**` list may name convenience artefacts first, so the first entry is
    never assumed. Of the entries not listed under *Convenience artefacts*, the one whose
    name says `source` / `src` is it; failing that, the one ending in the comment's
    `- Archive:` format. Anything but exactly one match leaves the digest unlabelled
    rather than labelled wrongly.
    """
    archive = re.search(r"^- Archive:\s*`([^`]+)`", text, re.MULTILINE)
    fmt = (archive.group(1).strip() if archive else "") or "tar.gz"
    convenience: set[str] = set()
    section = re.split(r"^#### Convenience artefacts\s*$", text, maxsplit=1, flags=re.MULTILINE)
    if len(section) == 2:
        convenience = set(re.findall(r"^- `([^`]+)` \(", section[1], re.MULTILINE))
    others = [a for a in artefacts if a not in convenience]
    # A name that says it is the source one wins: a custom build may name its archive in
    # another format than a binary tarball that is not declared as a convenience artefact.
    named = [a for a in others if SOURCE_NAME.search(a)]
    if len(named) == 1:
        return named[0]
    candidates = [a for a in others if a.endswith("." + fmt.lstrip("."))]
    return candidates[0] if len(candidates) == 1 else None


def parse_rc_comment(text: str) -> Record:
    """The reproducibility record from the planning-issue comment `release-rc-cut` Step 4 rendered.

    Fields still showing rc-cut's `_(paste from …)_` placeholder are absent, never invented.
    """
    found: dict[str, str | None] = {}
    patterns = {
        "commit": r"^- Commit:\s*(.+?)\s+—\s+repository\s+(\S+)\s*$",
        "epoch": r"^- `SOURCE_DATE_EPOCH`:\s*(.+)$",
        "sha512": r"^- sha512:\s*(.+)$",
        "swhid_rev": r"^- swhid_rev:\s*(.+)$",
        "swhid_dir": r"^- swhid_dir:\s*(.+)$",
        "artefacts": r"^- \*\*Artefacts:\*\*\s*(.+)$",
    }
    for line in text.splitlines():
        for key, pattern in patterns.items():
            match = re.match(pattern, line.strip())
            if not match:
                continue
            found[key] = match.group(1) if key == "artefacts" else _tick(match.group(1))
            if key == "commit":
                found["repository"] = match.group(2)
    swhid = found.get("swhid_dir")
    rev = (found.get("swhid_rev") or "").split(";")[0]
    if swhid and ";origin=" not in swhid and found.get("repository"):
        swhid = f"{swhid};origin={found['repository']}" + (f";anchor={rev}" if rev else "")
    sha512 = found.get("sha512")
    source = _source_artefact(text, re.findall(r"`([^`]+)`", found.get("artefacts") or ""))
    if sha512 and source:
        sha512 = f"{sha512} ({source})"
    return Record(
        repository=found.get("repository") if found.get("commit") else None,
        commit=found.get("commit"),
        swhid=swhid,
        epoch=found.get("epoch"),
        sha512=sha512,
    )


@dataclass
class VoteDraft:
    """The resolved inputs the `[VOTE]` draft and the planning-issue comment are rendered from."""

    version: str
    rc: str
    product_name: str
    meta: dict[str, Any]
    config: dict[str, Any] = field(default_factory=dict)
    electorate: str | None = None
    build: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_load(
        cls, loaded: dict[str, Any], *, product_name: str, electorate: str | None = None
    ) -> VoteDraft:
        meta = loaded.get("metadata") or {}
        version, rc = meta.get("version"), meta.get("rc_number")
        if not version or not rc:
            raise RenderError(
                "release-config load output has no version / rc_number: run it with --skill vote-draft <version>-rcN"
            )
        if not product_name:
            raise RenderError("--product-name is required (the project's display name, from project.md)")
        try:
            recipient = vote_list(loaded, electorate)
        except ValueError as exc:
            raise RenderError(str(exc)) from exc
        if electorate:
            meta = meta | {"vote_list": recipient}
        return cls(
            str(version),
            str(rc),
            product_name,
            meta,
            loaded.get("config") or {},
            electorate,
            loaded.get("build") or {},
        )

    @property
    def tag(self) -> str:
        return f"{self.version}-{self.rc}"

    @property
    def window_hours(self) -> int:
        raw = self.meta.get("vote_window_hours") or self.config.get("vote_window_hours") or 72
        try:
            return int(str(raw).strip())
        except ValueError as exc:
            raise RenderError(f"vote_window_hours={raw!r} is not an integer") from exc

    @property
    def vote_list(self) -> str:
        value = self.meta.get("vote_list") or self.config.get("vote_dev_list")
        if not value:
            raise RenderError("vote_dev_list is unset in release-management-config.md")
        return str(value)

    @property
    def vote_backend(self) -> str:
        return str(self.meta.get("vote_backend") or "manual")

    @property
    def dist_backend(self) -> str | None:
        value = self.config.get("release_dist_backend")
        return str(value) if value else None

    def render(self, text: str) -> str:
        return (
            fill_product(text, self.product_name)
            .replace("<version>-<rcN>", self.tag)
            .replace("<version>-rcN", self.tag)
            .replace("<version>", self.version)
            .replace("<rcN>", self.rc)
        )

    def staged_files(self) -> list[str]:
        """Every file under vote: each expected artefact, its signature and its digests."""
        names = [
            self.render(str(entry["name"]))
            for entry in self.build.get("expected_artefacts") or []
            if isinstance(entry, dict) and entry.get("name")
        ]
        suffixes = ["", ".asc", *(f".{digest}" for digest in self.build.get("digest_set") or [])]
        return [name + suffix for name in names for suffix in suffixes]

    @property
    def subject(self) -> str:
        return self.render(str(self.meta.get("subject_template") or DEFAULT_SUBJECT))

    def convenience(self) -> list[dict[str, Any]]:
        out = []
        for entry in self.meta.get("convenience_artefacts") or []:
            if isinstance(entry, dict) and entry.get("name"):
                own = str(entry.get("version") or self.version)
                out.append(entry | {"name": self.render(str(entry["name"]).replace("<version>", own))})
        return out


def embargo_warnings(text: str | None, *, where: str = "the --expedited reason") -> list[str]:
    """Public text that would leak the security framing onto the `[VOTE]` thread or the planning issue (Golden rule 4)."""
    hits = sorted({m.group(0) for m in EMBARGOED.finditer(text or "")})
    if not hits:
        return []
    return [
        (
            f"{where} names {', '.join(repr(h) for h in hits)}: the [VOTE] thread and the planning issue "
            "are public, so reword it neutrally (e.g. 'Time-sensitive fix release'), keep any approval the RM cited, "
            "tell the RM what was left out, and render again"
        )
    ]


def _notice(prefix: str, reason: str, tail: str) -> str:
    return f"[{prefix}: {reason.strip().rstrip('.')}{tail}]"


def verify_section(
    draft: VoteDraft, record: Record, *, atr_candidate_url: str | None, planning_issue: str | None
) -> str:
    """The *How to verify* section every `[VOTE]` carries, whichever backend sends it."""
    skill = draft.meta.get("verification_skill") or "magpie-release-management:verify-rc"
    record_lines = record.lines()
    first = f"{VERIFY_HEADING} before voting\n" + "-" * 42 + "\n"
    if record_lines:
        first += "\n".join(record_lines) + "\n\n"
    sections = [
        first + AGENTIC_PATH.format(skill=skill, tag=draft.tag),
        (
            "Manual path (the same checks, longhand):\n"
            f"  {draft.meta.get('verification_doc_url') or FRAMEWORK_REPRO + NO_PROJECT_PAGE}\n"
            f"  Reproducibility background: {draft.meta.get('reproducibility_doc_url') or FRAMEWORK_REPRO}"
        ),
    ]
    if draft.vote_backend == "atr":
        sections.append(f"ATR check results for this candidate:\n  {atr_candidate_url}")
    if draft.meta.get("signing_mode") == "ci-automated":
        sections.append(CI_SIGNED.format(planning_issue=planning_issue or "<planning-issue-url>"))
    sections.append(OBLIGATION)
    return "\n\n".join(sections)


def canned_verify_missing(
    draft: VoteDraft, body: str, record: Record, *, atr_candidate_url: str | None
) -> list[str]:
    """The mandatory *How to verify* items a canned body that has its own section leaves out.

    The generated section is not added to such a body, so these are only warned about:
    the reproducibility record (this RC's SWHID when the planning issue recorded one,
    else at least a SWHID line), the ATR candidate page under `vote_backend = atr`, and
    the trusted-hardware reminder under `signing_mode = ci-automated`.
    """
    lowered = body.lower()
    gaps = []
    if record.swhid:
        if record.swhid not in body:
            gaps.append(f"the reproducibility record: this RC's SWHID ({record.swhid}) is not in it")
    elif "swhid" not in lowered:
        gaps.append("the reproducibility record: it has no SWHID line")
    if draft.vote_backend == "atr" and atr_candidate_url and atr_candidate_url not in body:
        gaps.append(f"the ATR candidate page ({atr_candidate_url}), required when vote_backend = atr")
    if draft.meta.get("signing_mode") == "ci-automated" and "--trusted-hardware" not in body:
        gaps.append(
            "the trusted-hardware reminder (a committer's byte-identical rebuild with --trusted-hardware), "
            "required when signing_mode = ci-automated"
        )
    return gaps


def _missing(
    draft: VoteDraft,
    *,
    staging_url: str | None,
    tag_url: str | None,
    changelog_url: str | None,
    svn_revision: str | None,
    atr_candidate_url: str | None,
) -> list[str]:
    missing = [
        name
        for name, value in (
            ("staging_url", staging_url),
            ("tag_url", tag_url),
            ("changelog_url", changelog_url),
            ("keys_url", draft.meta.get("keys_url")),
        )
        if not value
    ]
    if draft.dist_backend == "svnpubsub" and not svn_revision:
        missing.append("svn_revision (required when release_dist_backend = svnpubsub)")
    if draft.vote_backend == "atr" and not atr_candidate_url:
        missing.append("atr_candidate_url (required when vote_backend = atr)")
    return missing


def nexus_staging_url(value: str | None) -> str | None:
    """The staging-repository URL to name in the `[VOTE]`, from an id or a URL.

    Accepts a `<name>-NNNN` id such as `maven-2471` or `orgapachecommons-1965`
    (Nexus profile names are not always derived from the groupId) or any URL
    that carries one (the `/content/repositories/` and
    `/service/local/staging/repository/` spellings). The id can come from the
    planning issue, so it is validated before it reaches the body: anything
    else is refused, never rendered. `snapshots` is refused too, because it
    is never a vote target.
    """
    if not value:
        return None
    match = NEXUS_URL_ID.search(value)
    repo = match.group(1) if match else value.strip().strip("`").rstrip("/")
    if not NEXUS_ID.fullmatch(repo):
        raise RenderError(
            f"nexus staging repository {repo!r} does not match the Nexus id shape "
            "<name>-NNNN: read it from the planning issue or "
            "release-build.md § JVM artefact checks, never guess it"
        )
    return f"{NEXUS_URL}/{repo}/"


def _atr_base(value: str | None) -> str:
    if not value or not str(value).strip():
        raise RenderError(
            "atr_platform_url is unset in release-management-config.md: set it to the ATR platform URL"
        )
    base = str(value).strip().rstrip("/")
    parts = urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        raise RenderError(f"atr_platform_url {value!r} is not an http(s) base URL")
    return base


def _atr_context(
    draft: VoteDraft,
    *,
    project: str | None,
    atr_vote_mode: str | None,
    atr_revision: str | None,
    atr_candidate_url: str | None,
) -> dict[str, str]:
    if atr_vote_mode not in ATR_VOTE_MODES:
        raise RenderError(
            "--atr-vote-mode is required when vote_backend = atr: pass email or trusted "
            "(the ATR project policy's policy_vote_mode)"
        )
    if not atr_revision or not str(atr_revision).strip():
        raise RenderError(
            "--atr-revision is required when vote_backend = atr: pass the ATR revision under vote "
            "(its number appears in the planning issue or `atr revisions`)"
        )
    revision = str(atr_revision).strip()
    project_slug = project or draft.config.get("project_dist_name") or "<project>"
    atr_project = configured_slug(draft.config, key="atr_project", fallback=project_slug, error=RenderError)
    atr_project = slug(atr_project, key="atr_project", error=RenderError)
    base = _atr_base(draft.meta.get("atr_platform_url"))
    vote_url = f"{base}/vote/{quote(atr_project, safe='')}/{quote(draft.version, safe='')}"
    manifest_url = (
        f"{base}/manifest/{quote(atr_project, safe='')}/{quote(draft.version, safe='')}/"
        f"{quote(revision, safe='')}"
    )
    return {
        "mode": atr_vote_mode,
        "project": atr_project,
        "revision": revision,
        "vote_url": vote_url,
        "manifest_url": manifest_url,
        "candidate_url": atr_candidate_url or vote_url,
        "download_url": f"{base}/download/path/{quote(atr_project, safe='')}/{quote(draft.version, safe='')}",
        "instructions": ATR_VOTE_INSTRUCTIONS[atr_vote_mode],
    }


def _headerless(body: str) -> str:
    """The body a file gets for `atr vote start --body-file`: no To:/Subject: header block."""
    lines = body.splitlines()
    index = 0
    while index < len(lines) and re.match(r"^(?:To|Cc|Bcc|Subject|Reply-To):", lines[index], re.IGNORECASE):
        index += 1
    if index == 0:
        return body.strip("\n")
    while index < len(lines) and not lines[index].strip():
        index += 1
    return "\n".join(lines[index:]).strip("\n")


def step2(
    draft: VoteDraft,
    *,
    tag_url: str | None,
    changelog_url: str | None,
    staging_url: str | None = None,
    svn_revision: str | None = None,
    record: Record | None = None,
    canned_body: str | None = None,
    expedited: str | None = None,
    skip_verify: str | None = None,
    atr_candidate_url: str | None = None,
    atr_revision: str | None = None,
    atr_vote_mode: str | None = None,
    atr_body_file: str = DEFAULT_ATR_BODY_FILE,
    nexus_staging_repo: str | None = None,
    planning_issue: str | None = None,
    project: str | None = None,
    rm_name: str = "<RM name>",
) -> dict[str, Any]:
    """Step 2: the `[VOTE]` subject and body, and the `atr vote start` command under `vote_backend = atr`."""
    record = record or Record()
    staging_url = staging_url or draft.meta.get("staging_url")
    nexus_url = nexus_staging_url(nexus_staging_repo or draft.meta.get("nexus_staging_repo"))
    atr_info = (
        _atr_context(
            draft,
            project=project,
            atr_vote_mode=atr_vote_mode,
            atr_revision=atr_revision,
            atr_candidate_url=atr_candidate_url,
        )
        if draft.vote_backend == "atr"
        else None
    )
    candidate_url = atr_info["candidate_url"] if atr_info else atr_candidate_url
    missing = _missing(
        draft,
        staging_url=staging_url,
        tag_url=tag_url,
        changelog_url=changelog_url,
        svn_revision=svn_revision,
        atr_candidate_url=candidate_url,
    )
    if missing:
        raise RenderError(
            "metadata missing, never invented: " + ", ".join(missing) + " — read it from the planning issue"
        )
    hours = draft.window_hours
    if hours < 72 and not expedited:
        raise RenderError(
            f"vote_window_hours ({hours}) is below the ASF 72-hour floor and --expedited <reason> was not passed (Golden rule 3)"
        )
    subject = draft.subject
    verify = verify_section(draft, record, atr_candidate_url=candidate_url, planning_issue=planning_issue)
    notices = []
    if draft.electorate:
        notices.append(
            f"Only {draft.electorate.upper()} members cast binding votes on this list. "
            f"Both the PPMC and IPMC votes must pass for {draft.tag}."
        )
    if expedited:
        notices.append(
            _notice(
                "EXPEDITED",
                expedited,
                ". ASF policy requires this deviation to be noted in the project's next board report.",
            )
        )
    if skip_verify:
        notices.append(
            _notice(
                "SKIP-VERIFY",
                "release-verify-rc was not run for this RC; the RM accepted this with the reason: "
                + skip_verify,
                ".",
            )
        )
    canned_missing_verify = False
    canned_verify_gaps: list[str] | None = None
    canned_missing_nexus = False
    if canned_body:
        body = draft.render(canned_body)
        for key, value in {
            "<vote_list>": draft.vote_list,
            "<staging_url>": staging_url,
            "<svn_revision>": svn_revision,
            "<tag_url>": tag_url,
            "<changelog_url>": changelog_url,
            "<keys_url>": draft.meta.get("keys_url"),
            "<vote_window_hours>": str(hours),
            "<swhid>": record.swhid,
            "<atr_candidate_url>": candidate_url,
            "<atr_vote_url>": atr_info["vote_url"] if atr_info else None,
            "<atr_manifest_url>": atr_info["manifest_url"] if atr_info else None,
            "<atr_vote_instructions>": atr_info["instructions"] if atr_info else None,
            "<nexus_staging_url>": nexus_url,
            "<planning_issue>": planning_issue,
            "<RM name>": rm_name,
        }.items():
            if value:
                body = body.replace(key, str(value))
        if atr_info:
            for key, value in {
                "{{REVIEW_URL}}": atr_info["vote_url"],
                "{{MANIFEST_URL}}": atr_info["manifest_url"],
                "{{VOTE_INSTRUCTIONS}}": atr_info["instructions"],
                "{{PROJECT_KEY}}": atr_info["project"],
                "{{PROJECT_NAME}}": draft.product_name,
                "{{VERSION}}": draft.version,
                "{{REVISION}}": atr_info["revision"],
                "{{KEYS_FILE}}": draft.meta.get("keys_url"),
                "{{TAG}}": draft.tag,
                "{{DURATION}}": str(hours),
            }.items():
                if value:
                    body = body.replace(key, str(value))
            leftover_braces = sorted(set(ATR_BRACE.findall(body)))
            if leftover_braces:
                raise RenderError(
                    "the [VOTE] body still has an ATR template variable after rendering: "
                    + ", ".join(leftover_braces)
                    + " — fill it in or remove it; atr vote start --body-file sends the body verbatim"
                )
        leftover = sorted({m.group(0) for m in LEFTOVER.finditer(body)} - {RM_PLACEHOLDER})
        if leftover:
            raise RenderError(
                "canned_body still has a placeholder after rendering: "
                + ", ".join(leftover)
                + " — pass the value it needs (never invented), or remove it from the project's canned [VOTE] block"
            )
        if draft.electorate:
            # A project template can hard-code the dev list. It must never redirect the IPMC vote.
            headers = re.findall(
                r"^(?:To|Cc|Bcc|Reply-To):.*(?:\n[ \t]+.*)*", body, re.IGNORECASE | re.MULTILINE
            )
            recipient = f"To: {draft.vote_list}"
            if not headers:
                body = f"{recipient}\n\n{body}"
            elif headers != [recipient]:
                raise RenderError(
                    "a podling canned_body must address only the selected list with To: <vote_list>"
                )
        body = body.rstrip("\n")
        canned_missing_nexus = nexus_url is not None and nexus_url not in body
        if VERIFY_HEADING.lower() not in body.lower():
            canned_missing_verify = True
            body += "\n\n" + verify
        else:
            canned_verify_gaps = canned_verify_missing(draft, body, record, atr_candidate_url=candidate_url)
        if notices:
            body += "\n\n" + "\n\n".join(notices)
    else:
        staged = f"  {staging_url}" + (
            f"\n  (SVN revision: r{svn_revision})" if draft.dist_backend == "svnpubsub" else ""
        )
        files = draft.staged_files() if atr_info and draft.dist_backend == "atr" else []
        if atr_info and files:
            # ATR is the only staging location: link each file, which opens without an ASF login.
            staged = "\n".join(f"  {atr_info['download_url']}/{quote(name, safe='')}" for name in files)
        blocks = [
            f"To: {draft.vote_list}\nSubject: {subject}",
            "Hi all,",
            f"I propose we release the following artifacts as {draft.product_name} {draft.version}.",
            f"The release artifacts, signatures, and checksums are available at:\n{staged}",
            *(
                [f"The JVM artefacts are staged in the Nexus staging repository:\n  {nexus_url}"]
                if nexus_url
                else []
            ),
            f"The release tag to be voted upon:\n  {tag_url}",
            f"The changelog for this release:\n  {changelog_url}",
            f"Keys to verify artifact signatures:\n  {draft.meta.get('keys_url')}",
            *(
                [
                    f"The ATR vote page:\n  {atr_info['vote_url']}",
                    f"The file manifest for ATR revision {atr_info['revision']}:\n  {atr_info['manifest_url']}",
                ]
                if atr_info
                else []
            ),
        ]
        entries = draft.convenience()
        if entries:
            rows = [
                f"  {e['name']}  —  staged at {e.get('staging') or 'dist-dev'}"
                + ("  — included in this vote" if e.get("vote_included") else "")
                for e in entries
            ]
            modes = ", ".join(dict.fromkeys(str(e.get("reproducibility") or "off") for e in entries))
            blocks.append(
                "Convenience artefacts (built from the source above; not the release itself):\n"
                + "\n".join(rows)
                + "\n  Each one is verified by rebuilding it from the tag and comparing\n"
                f"  ({modes}); a convenience artefact that does not\n"
                "  reproduce from the voted source will be withheld from publication."
            )
        blocks += [
            verify,
            *([atr_info["instructions"]] if atr_info else []),
            (
                "Please vote to release:\n"
                f"  [ ] +1  Release {draft.product_name} {draft.version}\n"
                "  [ ] +0\n"
                "  [ ] -1  Do not release (please comment with specific reasons)"
            ),
            f"This vote is open for at least {hours} hours.",
            *notices,
            f"Thanks,\n{rm_name}",
        ]
        body = "\n\n".join(blocks)
    atr = ""
    atr_body = ""
    atr_body_path: str | None = None
    if atr_info:
        atr_body_path = atr_body_file or DEFAULT_ATR_BODY_FILE
        command_path = atr_body_path if SCRATCH_PATH.match(atr_body_path) else w(atr_body_path)
        atr = ATR_COMMAND.format(
            vote_list=w(draft.vote_list),
            hours=w(hours),
            subject=dq(subject),
            body_file=command_path,
            publish_note=comment(
                "--no-auto-publish is REQUIRED: publishing is the separate Finish step in ATR, after the vote."
                if draft.dist_backend == "atr"
                else "--no-auto-publish is REQUIRED: ATR must not publish, the dist backend owns promotion."
            ),
            revision=f"--revision {w(atr_info['revision'])} \\\n  ",
            project=w(atr_info["project"]),
            version=w(draft.version),
            concerns=comment(
                f"If atr check concerns {atr_info['project']} {draft.version} lists concern-group keys,"
            ),
        )
        atr_body = _headerless(body)
    warnings = embargo_warnings(
        f"{subject}\n{body}",
        where="the public [VOTE] draft (its subject, body, or an --expedited / --skip-verify-check reason in it)",
    )
    if not draft.meta.get("verification_doc_url"):
        warnings.append(
            "vote_verification_doc_url is unset: the body links the framework's reproducibility.md and says the "
            "project page is missing; add the key (release-management-config.md § Vote)"
        )
    if canned_missing_verify:
        warnings.append(
            f"canned_body has no '{VERIFY_HEADING}' section: it was appended; the project's canned [VOTE] block should gain it"
        )
    if canned_missing_nexus:
        warnings.append(
            f"canned_body has no '<nexus_staging_url>' placeholder: the Nexus staging repository for this RC ({nexus_url}) is not named in it; the project's canned [VOTE] block should gain it"
        )
    if canned_verify_gaps is not None:
        warnings.append(
            f"canned_body carries its own '{VERIFY_HEADING}' section, so the generated one was not added: "
            "the canned section must itself carry the reproducibility record (the SWHID line), the agentic "
            "verification command, the manual verification page, the ATR candidate page under vote_backend = atr, "
            "and the trusted-hardware reminder under signing_mode = ci-automated"
        )
        warnings += [
            f"canned_body's '{VERIFY_HEADING}' section is missing {gap}" for gap in canned_verify_gaps
        ]
    if nexus_url and not nexus_staging_repo and draft.meta.get("nexus_staging_repo"):
        warnings.append(
            "nexus_staging_url came from nexus_staging_repo in release-build.md, which can name the previous RC: "
            "confirm it is this RC's staging repository, or pass the id from the planning issue as --nexus-staging-repo"
        )
    text = f"Subject: {subject}\n\n{body}" + (f"\n\n{atr}" if atr else "")
    out: dict[str, Any] = {
        "subject": subject,
        "body": body,
        "vote_window_hours": hours,
        "vote_backend": draft.vote_backend,
        "atr_vote_command": atr,
        "nexus_staging_url": nexus_url,
        "expedited": bool(expedited),
        "skip_verify_logged": bool(skip_verify),
        "verify_section_appended": canned_missing_verify,
        "canned_verify_missing": canned_verify_gaps or [],
        "warnings": warnings,
        "text": text,
    }
    if atr_info:
        out |= {
            "atr_vote_mode": atr_info["mode"],
            "atr_vote_url": atr_info["vote_url"],
            "atr_manifest_url": atr_info["manifest_url"],
            "atr_body_file": atr_body_path,
            "atr_vote_body": atr_body,
        }
    return out


def parse_time(value: str) -> datetime:
    """`2026-06-11T15:00:00Z`, `2026-06-11 15:00 UTC` or any ISO-8601 time with an offset."""
    text = value.strip()
    if text.upper().endswith(" UTC"):
        text = text[:-4].strip() + "+00:00"
    text = text.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise RenderError(f"--sent-at {value!r} is not an ISO-8601 time") from exc
    if parsed.tzinfo is None:
        raise RenderError(f"--sent-at {value!r} carries no timezone; give it in UTC")
    return parsed.astimezone(UTC)


def _utc(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def step3(
    draft: VoteDraft, *, sent_at: str, subject: str | None = None, expedited: str | None = None
) -> dict[str, Any]:
    """Step 3: the proposed planning-issue comment, with the window-close time computed."""
    sent = parse_time(sent_at)
    hours = draft.window_hours
    closes = sent + timedelta(hours=hours)
    subject = subject or draft.subject
    if expedited:
        lines = [
            f"**Vote open (expedited):** `{subject}`",
            f"sent to `{draft.vote_list}` on {_utc(sent)}.",
            f"Vote window closes: {_utc(closes)} (minimum, {hours}-hour expedited window).",
            "",
            f"**Expedited:** {expedited.strip().rstrip('.')}.",
            "Reminder: note this deviation in the project's next board report per ASF policy.",
        ]
    else:
        lines = [
            f"**Vote open:** `{subject}`",
            f"sent to `{draft.vote_list}` on {_utc(sent)}.",
            f"Vote window closes: {_utc(closes)} (minimum).",
        ]
    if draft.electorate:
        lines += [
            "",
            f"{draft.electorate.upper()} vote for {draft.tag}. Both the PPMC and IPMC votes must pass for this RC.",
            f"Next step: `release-vote-tally` with `--electorate {draft.electorate}` after this window closes.",
        ]
    else:
        lines += ["", "Next step: `release-vote-tally` after the window closes."]
    comment = "\n".join(lines)
    return {
        "comment_body": comment,
        "proposed": True,
        "window_closes_utc": closes.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "warnings": embargo_warnings(comment, where="the public planning-issue comment"),
        "text": comment,
    }


def verdict(
    preflight: dict[str, Any],
    *,
    planning_issue: str | None,
    verify_rc_verdict: str,
    verify_rc_for: str | None,
) -> dict[str, Any]:
    """Step 0: the tool's blockers plus the planning-issue and verify-rc gates (Golden rule 5)."""
    values = preflight.get("values") or {}
    blockers = [str(b) for b in preflight.get("blockers") or []]
    warnings = [str(w) for w in preflight.get("warnings") or []]
    skip = bool(values.get("skip_verify_override"))
    version, rc = values.get("version"), values.get("rc_number")
    tag = f"{version}-{rc}" if version and rc else None
    # Fail closed: a preflight for another skill, one that did not report ok, or one
    # without the RC identity can never let the verify-rc gate (Golden rule 5) be skipped.
    if preflight.get("skill") != "vote-draft":
        blockers.append(
            f"the preflight output is for skill {preflight.get('skill')!r}, not 'vote-draft': "
            "run release-config preflight --skill vote-draft <version>-rcN"
        )
    if preflight.get("ok") is not True and not blockers:
        blockers.append("release-config preflight did not report ok: true; re-run it and fix what it reports")
    if tag is None and not skip:
        blockers.append(
            "the preflight values carry no version / rc_number, so the release-verify-rc gate cannot be checked: "
            "run release-config preflight --skill vote-draft <version>-rcN"
        )
    if not planning_issue:
        blockers.append(
            "no planning issue found: pass --planning-issue <url>, or open one on <upstream> labelled release-planning "
            "with the version in its title"
        )
    if verify_rc_verdict not in VERDICTS:
        raise RenderError(f"--verify-rc-verdict must be one of {', '.join(VERDICTS)}")
    if not skip and tag:
        same_rc = verify_rc_for == tag
        if verify_rc_verdict == "none" or not verify_rc_for:
            blockers.append(
                f"release-verify-rc has not reported PASS for {tag}: no verify-rc comment on the planning issue. "
                "Run release-verify-rc, or pass --skip-verify-check with a reason."
            )
        elif not same_rc:
            other = verify_rc_for.rsplit("-", 1)[-1]
            blockers.append(
                f"release-verify-rc has not reported PASS for {tag}; the latest verify result is for {other}, not {rc}. "
                f"Run release-verify-rc for {rc}, or pass --skip-verify-check with a reason."
            )
        elif verify_rc_verdict == "FAIL":
            blockers.append(
                f"release-verify-rc reported FAIL for {tag}: fix the RC, or pass --skip-verify-check with a reason."
            )
        elif verify_rc_verdict == "PASS-WITH-WARNINGS":
            warnings.append(
                f"release-verify-rc reported PASS-WITH-WARNINGS for {tag}: surface the warnings to the RM before drafting."
            )
    return {
        "verdict": "blocked" if blockers else "proceed",
        "blockers": blockers,
        "skip_verify_override": skip,
        "expedited": bool(values.get("expedited")),
        "warnings": warnings,
    }
