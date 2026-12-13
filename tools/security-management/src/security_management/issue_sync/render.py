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
"""The Guardrails check over everything the proposal would write, and the Step 6 recap.

`check` reads each tracker- or reporter-bound passage the proposal carries
(`surfaces`: `{kind, text}` with `kind` one of `body_patch`,
`status_comment`, `rollup`, `issue_body`, `email`; `observed` is the one
place a reporter score may appear) and reports, one per passage and
guardrail, in passage order, content guardrails before formatting ones:

- *Never propagate a reporter-supplied CVSS score* — a CVSS score, vector
  or a score with a qualitative label outside `observed`;
- *Never name or describe other ASF projects' vulnerabilities* — another
  ASF project's name, or a cross-project phrase; `own_names` drops a name
  from the list everywhere, `own_packages` (the project's own package or
  provider identifiers) only where the name is part of one of them, and
  `own_integration_names` adds exact phrases when some declared package
  names that ASF project;
- *Linking CVEs* — a bare CVE ID on a markdown surface; in a reporter
  email the bare ID is right and the CVE-tool URL is the violation;
- *Linking tracker issues* — a bare `#NNN`;
- *Private list in Bcc only* — an `email` surface whose `to` or `cc`
  names the project's `private_list` (top-level key): reporters are
  never given that address, so it may only ride in Bcc;
- *No template marker in a reporter email* — an `email` surface still
  carrying a template slot: the `[Inline addition for this report]` label,
  a `HERE ... FOLLOWS` slot, a leading `TODO`, an `[ALL CAPS SLOT]` or a
  `<Placeholder>` (`shared.drafting.template_markers`).

The model still reads the surfaces for what a pattern cannot see; this is
the floor, not the whole check.

`recap` links the tracker, the rollup comment, the embedded CVE JSON (or
says no CVE is allocated), the milestone, the draft and its thread, and
repeats the next step.
"""

import re
import string
from collections.abc import Mapping
from typing import Any

from security_management.cve_allocate.gate import record_url
from security_management.shared import drafting, recipients, refs
from security_management.shared.rollup import code, one_line

CVSS = "Never propagate a reporter-supplied CVSS score"
OTHER_ASF = "Never name or describe other ASF projects' vulnerabilities"
LINK_CVE = "Linking CVEs"
LINK_TRACKER = "Linking tracker issues"
PRIVATE_BCC = "Private list in Bcc only"
TEMPLATE = "No template marker in a reporter email"
MARKDOWN = ("body_patch", "status_comment", "rollup", "issue_body")
_CVSS = re.compile(
    r"\bCVSS\b|\bAV:[NALP](?:/[A-Za-z]{1,3}:[A-Za-z])+|\b\d{1,2}\.\d[ \t]?\(?(?:low|medium|high|critical)\b",
    re.IGNORECASE,
)
_CVE = re.compile(r"CVE-\d{4}-\d{4,7}")
_CROSS = re.compile(
    r"also reported against|cross-project|other apache projects|sister project|the same finder also",
    re.IGNORECASE,
)
_INTEGRATION_WORDS = frozenset(
    {
        "adapter",
        "adapters",
        "backend",
        "backends",
        "client",
        "clients",
        "connector",
        "connectors",
        "executor",
        "executors",
        "extension",
        "extensions",
        "hook",
        "hooks",
        "integration",
        "integrations",
        "operator",
        "operators",
        "plugin",
        "plugins",
        "provider",
        "providers",
        "sensor",
        "sensors",
        "transfer",
        "transfers",
        "trigger",
        "triggers",
    }
)


# The CVE-tool host as a URL host, not a substring check: this scans text, it sanitises nothing.
def _cve_tool_pattern(cve_tool_url: object = None) -> re.Pattern[str] | None:
    host = drafting.cve_tool_host(cve_tool_url)
    if host in drafting.PUBLIC_CVE_HOSTS:
        return None
    return re.compile(r"(?:https?://)?(?<![\w.-])" + re.escape(host) + r"(?![\w-])", re.IGNORECASE)


_BREAK = re.compile(r"(?<=[.!?])\s+")


def _sentences(text: str) -> list[str]:
    """`text` as sentences: a break is `.`, `!` or `?` then whitespace, so a URL stays whole."""
    joined = re.sub(r"\s*\n\s*", " ", text.strip())
    return [s.strip() for s in _BREAK.split(joined) if s.strip()]


def _bare_cves(sentence: str) -> list[str]:
    linked = {m.group(1) for m in re.finditer(r"\[`?(CVE-\d{4}-\d{4,7})`?\]\(", sentence)}
    in_urls = {c for url in re.findall(r"https?://\S+", sentence) for c in _CVE.findall(url)}
    return [c for c in _CVE.findall(sentence) if c not in linked and c not in in_urls]


def _package_entries(packages: object) -> list[tuple[str, set[str]]]:
    entries: list[tuple[str, set[str]]] = []
    for package in packages if isinstance(packages, list) else []:
        ident = str(package).strip()
        if ident:
            entries.append((ident, {p for p in re.split(r"[-._/]+", ident.lower()) if len(p) > 2}))
    return entries


def _own_package_patterns(entries: list[tuple[str, set[str]]], names: list[str]) -> list[re.Pattern[str]]:
    """What reads as the project's own package, not another ASF project: masked before the name check.

    Each identifier in `packages` (the project's own package or provider
    names, such as `<project>-providers-<name>`) is masked where it appears
    whole. A listed ASF name that is one of an identifier's parts is also
    masked where the next word is another part of it, singular or plural:
    `<Name> provider` for `...-providers-<name>`. The name anywhere else
    still fires.
    """
    patterns: list[re.Pattern[str]] = []
    for ident, parts in entries:
        patterns.append(re.compile(r"(?<![\w.-])" + re.escape(ident) + r"(?![\w-])", re.IGNORECASE))
        for name in names:
            if name.lower() not in parts:
                continue
            words = sorted({p[:-1] if p.endswith("s") else p for p in parts - {name.lower(), "apache"}})
            if words:
                patterns.append(
                    re.compile(
                        r"\b(?:Apache\s+)?" + re.escape(name)
                        + r"\s+(?i:(?:" + "|".join(map(re.escape, words)) + r")s?)\b"
                    )
                )  # fmt: skip
    return patterns


def _own_integration_patterns(
    aliases: object,
    entries: list[tuple[str, set[str]]],
    own: set[str],
) -> tuple[list[tuple[re.Pattern[str], str, str]], str | None]:
    """Compile safe exact aliases and name the first configuration error.

    An alias has to name exactly one ASF project with the detector's case
    rules; after that name is removed, every remaining space- or hyphen-
    separated word has to come from the closed integration vocabulary.
    It also has to have some declared own package that names the project.
    Aliases for a project in `own_names` are redundant and ignored.
    """
    if aliases is None:
        return [], None
    if not isinstance(aliases, list):
        return [], "own_integration_names must be a list of non-empty exact phrases"
    project = re.compile(
        r"\b(?:Apache\s+)?(?P<name>" + "|".join(map(re.escape, drafting.ASF_PROJECTS)) + r")\b"
    )
    patterns: list[tuple[re.Pattern[str], str, str]] = []
    for value in aliases:
        if not isinstance(value, str) or not (alias := value.strip()):
            return [], "own_integration_names must be a list of non-empty exact phrases"
        matches = list(project.finditer(alias))
        if len(matches) != 1:
            return [], f"own_integration_names alias {alias!r} must name exactly one ASF project"
        name = matches[0].group("name")
        name_lower = name.lower()
        if name_lower in own:
            continue
        remainder = re.sub(r"\b(?:Apache\s+)?" + re.escape(name) + r"(?:['\u2019]s)?\b", "", alias, count=1)
        words = [
            word.lower()
            for part in re.split(r"[\s-]+", remainder)
            if (word := part.strip(string.punctuation + "\u2018\u2019\u201c\u201d"))
        ]
        if not words or any(word not in _INTEGRATION_WORDS for word in words):
            allowed = ", ".join(sorted(_INTEGRATION_WORDS))
            return [], (
                f"own_integration_names alias {alias!r} must contain only integration words "
                f"beyond the ASF project name; allowed words: {allowed}"
            )
        if not any(name_lower in parts for _, parts in entries):
            return [], f"own_integration_names alias {alias!r} has no matching own_packages entry"
        pattern = re.compile(r"(?<![\w.-])" + re.escape(alias) + r"(?![\w-])", re.IGNORECASE)
        patterns.append((pattern, alias, name))
    return patterns, None


def _own_integration_hint(
    matched_names: list[str],
    entries: list[tuple[str, set[str]]],
    aliases: list[tuple[re.Pattern[str], str, str]],
) -> str | None:
    for name in matched_names:
        packages = [ident for ident, parts in entries if name.lower() in parts]
        if not packages:
            continue
        configured = [alias for _, alias, project in aliases if project.lower() == name.lower()]
        package_text = ", ".join(repr(package) for package in packages)
        alias_text = ", ".join(repr(alias) for alias in configured) if configured else "none"
        return (
            f"Reword or remove the project name. Only if {name} names this project's own provider, "
            "hook or operator, add that exact integration phrase to own_integration_names; never add "
            "the other project's server, broker, releases or issues. "
            f"Matching own_packages: {package_text}; configured aliases: {alias_text}."
        )
    return None


def check(data: Mapping[str, Any]) -> dict[str, Any]:
    own = {str(n).lower() for n in data.get("own_names") or []}
    is_asf = str(data.get("organization") or "ASF").strip().upper() == "ASF"  # unset fails closed
    names = [n for n in drafting.ASF_PROJECTS if n.lower() not in own] if is_asf else []
    other = re.compile(r"\b(?:Apache\s+)?(?P<name>" + "|".join(names) + r")\b") if names else None
    package_entries = _package_entries(data.get("own_packages"))
    own_packages = _own_package_patterns(package_entries, names)
    own_integrations, integration_error = (
        _own_integration_patterns(data.get("own_integration_names"), package_entries, own)
        if is_asf
        else ([], None)
    )
    if integration_error:
        return {"ok": False, "refused": integration_error}
    cve_tool = _cve_tool_pattern(data.get("cve_tool_url"))
    violations: list[dict[str, str]] = []
    for surface in data.get("surfaces") or []:
        kind = str(surface.get("kind") or "")
        if kind == "observed":
            continue
        if kind == "email":
            named = recipients.private_in_recipients(
                data.get("private_list"), surface.get("to"), surface.get("cc")
            )
            violations.extend(
                {"surface": kind, "guardrail": PRIVATE_BCC, "evidence": f"To/Cc: {a}"} for a in named
            )
            violations.extend(
                {"surface": kind, "guardrail": TEMPLATE, "evidence": f"line {h['line']}: {h['text']}"}
                for h in drafting.template_markers(str(surface.get("text") or ""))
            )
        for sentence in _sentences(str(surface.get("text") or "")):
            found: list[tuple[str, str | None]] = []
            if _CVSS.search(sentence):
                found.append((CVSS, None))
            unowned = sentence
            for pattern in own_packages:
                unowned = pattern.sub(" ", unowned)
            for pattern, _, _ in own_integrations:
                unowned = pattern.sub(" ", unowned)
            matched_names = (
                list(dict.fromkeys(match.group("name") for match in other.finditer(unowned)))
                if other is not None
                else []
            )
            if matched_names or _CROSS.search(sentence):
                found.append(
                    (OTHER_ASF, _own_integration_hint(matched_names, package_entries, own_integrations))
                )
            if kind == "email":
                if cve_tool is not None and cve_tool.search(sentence):
                    found.append((LINK_CVE, None))
            elif kind in MARKDOWN:
                if _bare_cves(sentence):
                    found.append((LINK_CVE, None))
                if refs.bare_refs(sentence):
                    found.append((LINK_TRACKER, None))
            for guardrail, hint in found:
                violation = {"surface": kind, "guardrail": guardrail, "evidence": sentence}
                if hint:
                    violation["hint"] = hint
                violations.append(violation)
    return {"ok": True, "clean": not violations, "violations": violations}


DISPOSITIONS = {
    "valid": "VALID",
    "defense-in-depth": "DEFENSE-IN-DEPTH",
    "invalid": "INVALID",
    "info-only": "INFO-ONLY",
    "duplicate": "duplicate",
}
# Only a VALID decision is followed by a published announcement.
ANNOUNCED_LATER = frozenset({"VALID"})


def _disposition(value: object) -> str | None:
    return DISPOSITIONS.get(re.sub(r"[\s_]+", "-", one_line(value).lower()))


def _silenced(user: object) -> bool:
    """`suggest_model_update: false` in the `security_issue_sync` block of the resolved `user.md`."""
    if not isinstance(user, Mapping):
        return False
    value = user.get("suggest_model_update")
    nested = user.get("security_issue_sync")
    if value is None and isinstance(nested, Mapping):
        value = nested.get("suggest_model_update")
    return value is False or one_line(value).lower() in {"false", "no", "off"}


def model_update_offer(data: Mapping[str, Any]) -> dict[str, Any]:
    """The closing offer of `security-model-update` when the run recorded a disposition.

    `decisions` lists what the run applied or recorded, `{issue, disposition,
    announced, issue_url}`; a disposition outside VALID, DEFENSE-IN-DEPTH,
    INVALID, INFO-ONLY and duplicate is ignored. The offer is withheld when the
    user declined it earlier in the session (`declined`) or turned it off
    (`user`: the `security_issue_sync` block of the resolved `user.md`,
    `suggest_model_update: false`). A VALID decision whose tracker is not
    `announced` is listed as waiting for the published announcement.
    """
    tracker = str(data["tracker"])
    platform = str(data.get("platform") or "github")
    recorded: list[tuple[str, str, Mapping[str, Any]]] = []
    for item in data.get("decisions") or []:
        if not isinstance(item, Mapping) or item.get("issue") in (None, ""):
            continue
        disposition = _disposition(item.get("disposition"))
        if disposition:
            link = refs.tracker_link(tracker, item["issue"], item.get("issue_url"), platform)
            recorded.append((disposition, link, item))
    result: dict[str, Any] = {
        "offer": False,
        "reason": None,
        "decisions": len(recorded),
        "waiting": [],
        "lines": [],
    }
    if not recorded:
        result["reason"] = "no decision recorded"
        return result
    if data.get("declined") is True:
        result["reason"] = "declined this session"
        return result
    if _silenced(data.get("user")):
        result["reason"] = "turned off in user.md"
        return result
    groups: dict[str, list[str]] = {}
    for disposition, link, _ in recorded:
        groups.setdefault(disposition, []).append(link)
    listed = "; ".join(f"{name}: {', '.join(links)}" for name, links in groups.items())
    waiting = [
        link for disposition, link, item in recorded
        if disposition in ANNOUNCED_LATER and item.get("announced") is not True
    ]  # fmt: skip
    lines = [
        f"- Decisions recorded: {listed}.",
        (
            "- Offer: run `security-model-update` over the decisions made since the model's last revision date,"
            " to propose model entries from them. Nothing runs unless you ask;"
            " `no` skips it for this session, and `security_issue_sync.suggest_model_update: false`"
            " in your `user.md` turns the offer off."
        ),
        "- VALID decisions are not proposed as model entries; each joins the update's regression check"
        " only once its announcement is published"
        + (f"; still waiting: {', '.join(waiting)}." if waiting else "."),
    ]
    result.update({"offer": True, "waiting": waiting, "lines": lines})
    return result


def offer(data: Mapping[str, Any]) -> dict[str, Any]:
    """`model-update-offer`: the offer alone, for the bulk-mode recap."""
    result = model_update_offer(data)
    text = "\n".join(result["lines"])
    return {"ok": True, **result, "text": text + "\n" if text else "", "bare_refs": refs.bare_refs(text)}


def recap(data: Mapping[str, Any]) -> dict[str, Any]:
    tracker = str(data["tracker"])
    issue = data["issue"]
    platform = str(data.get("platform") or "github")
    issue_url = one_line(data.get("issue_url")) or (
        f"https://github.com/{tracker}/issues/{int(issue)}" if platform == "github" else ""
    )
    lines = [
        f"**Sync complete on {refs.tracker_link(tracker, issue, data.get('issue_url'), platform)}.**",
        "",
    ]
    applied = [one_line(c) for c in data.get("applied") or []]
    skipped = [one_line(c) for c in data.get("skipped") or []]
    lines.append("- Changed: " + ("; ".join(applied) if applied else "nothing") + ".")
    if skipped:
        lines.append("- Skipped: " + "; ".join(skipped) + ".")
    comment = one_line(data.get("rollup_comment"))
    if comment:
        cid = re.search(r"(\d+)$", comment)
        anchor = f"#issuecomment-{cid.group(1)}" if cid else ""
        lines.append(
            f"- Status rollup: [entry]({issue_url}{anchor})" if issue_url else f"- Status rollup: `{anchor}`"
        )
    milestone = data.get("milestone") or {}
    if milestone.get("number"):
        url = f"https://github.com/{tracker}/milestone/{int(milestone['number'])}"
        lines.append(f"- Milestone: [{one_line(milestone.get('title'))}]({url})")
    else:
        lines.append("- Milestone: none set.")
    cve_id = one_line(data.get("cve_id"))
    if cve_id:
        link = record_url(str(data["record_url_template"]), cve_id)
        anchor = f"#cve-json--paste-ready-for-{cve_id.lower()}"
        json_link = f"[embedded CVE JSON]({issue_url}{anchor})" if issue_url else code(anchor)
        lines.append(f"- CVE: [`{cve_id}`]({link}); {json_link}.")
    else:
        lines.append("- CVE: none allocated yet, so the CVE JSON regeneration was skipped.")
        if data.get("allocate_url"):
            lines.append(f"- Allocate one at {one_line(data['allocate_url'])} (`security-cve-allocate`).")
    for draft in data.get("drafts") or []:
        thread = one_line(draft.get("thread_url"))
        where = f" on [the thread]({thread})" if thread else ""
        lines.append(
            f"- Draft {code(draft.get('id') or 'pending')} waiting in Gmail{where}: review and send it."
        )
    lines += ["", f"**Next:** {one_line(data.get('next_step'))}"]
    model = model_update_offer(data)
    if model["offer"]:
        lines += ["", "**Model update:**", *model["lines"]]
    text = refs.linkify("\n".join(lines), tracker) + "\n"
    return {
        "text": text,
        "bare_refs": refs.bare_refs(text),
        "model_update_offer": {k: model[k] for k in ("offer", "reason", "decisions", "waiting")},
    }
