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
"""Reporter drafts the security skills share: the backend choice and the leak scan.

- `backend` picks the drafting backend per `tools/gmail/draft-backends.md`:
  `maildir` when configured, else `oauth_curl` (the `gmail-plaintext` MCP
  server), and the discouraged `claude_ai_mcp` only without OAuth
  credentials and with no link in the body, since it rewrites links.
- `anchor` is what each backend needs to attach the draft to the inbound thread;
  `oauth_curl` falls back to the root `Message-ID` when there is no Gmail thread.
- `scan` greps a composed body before it is drafted: any `<tracker>`
  reference (the reporter cannot open it), the CVE-tool URL, a bare `#NNN`,
  a re-opening phrase, a CVSS score, the AGENTS.md list of other ASF
  project names, and any template marker left in it (`template_markers`).
  Writing the body stays the agent's job.
- `strip_inline_labels` removes the `> **[Inline addition for this report]**`
  label that marks a case-specific augmentation for the reviewer, keeping the
  augmentation text, so the label never reaches the reporter.
"""

import re
import urllib.parse
from collections.abc import Iterable, Mapping
from typing import Any

from security_management.shared import refs

ASF_PROJECTS = (
    "Superset", "Allura", "Tomcat", "Kafka", "Spark", "Cassandra", "Hadoop", "Hive", "HTTPD", "Struts",
    "Solr", "Zookeeper", "Beam", "Flink", "NiFi", "Pulsar", "CloudStack", "OFBiz", "Commons", "Lucene",
    "Camel", "Druid", "ActiveMQ", "Guacamole", "Shiro", "CXF", "Iceberg",
)  # fmt: skip
_CROSS_PROJECT = re.compile(
    r"also reported against|cross-project|other apache projects|sister project|the same finder also",
    re.IGNORECASE,
)
_REOPEN = re.compile(
    r"happy to discuss further|open to other views|let us know if you disagree", re.IGNORECASE
)
_CVSS = re.compile(r"CVSS|\bAV:[NALP]\b|\b\d{1,2}\.\d\s*\(?(?:low|medium|high|critical)\b", re.IGNORECASE)
# Template markers: the slots a canned response or a skill's draft shape carries
# until someone fills them; a body still holding one was drafted from an unfilled
# template. Narrow by design: a markdown link `[text](url)`, a mail address or URL
# in `<...>`, a generic type such as `List<String>` and an HTML tag never match.
_INLINE_LABEL = re.compile(r"\[\s*inline addition\b[^\]\n]*\]", re.IGNORECASE)
_FILL_HERE = re.compile(r"\bHERE(?: [A-Z]+)+ FOLLOWS\b")
_TODO = re.compile(r"^\s*TODO\b")
_CAPS_SLOT = re.compile(r"\[[A-Z][A-Z0-9]*(?:[ _-][A-Z0-9]+)+\](?!\()")
_ANGLE_SLOT = re.compile(r"(?<!\w)<([A-Za-z][A-Za-z0-9]*(?:[ _-][A-Za-z0-9]+)*)>")
# Framework placeholders (docs/placeholders.md) and the lower-case slots canned responses use.
_KNOWN_SLOTS = frozenset({
    "tracker", "upstream", "project", "product", "reporter", "name", "version", "date", "url",
})  # fmt: skip
_HTML_TAGS = frozenset({
    "a", "b", "i", "u", "p", "br", "hr", "em", "strong", "code", "pre", "div", "span", "img", "svg",
    "script", "style", "iframe", "body", "html", "head", "title", "form", "input", "textarea", "button",
    "select", "option", "table", "tr", "td", "th", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "meta", "link", "object", "embed", "video", "audio", "source", "base", "frame", "math", "details",
})  # fmt: skip
_QUOTED = re.compile(r"^\s*>")
_LABEL_PREFIX = re.compile(
    r"^(?P<quote>[ \t]*>[ \t]?)?[ \t]*(?:\*\*|__)?\[\s*inline addition\b[^\]\n]*\](?:\*\*|__)?[ \t]*:?[ \t]*",
    re.IGNORECASE,
)
_DEFAULT_CVE_TOOL_URL = "https://cveprocess.apache.org"
_DEFAULT_CVE_TOOL_HOST = urllib.parse.urlparse(_DEFAULT_CVE_TOOL_URL).hostname or ""
# The public CVE record: a link to it is allowed once the CVE is published, so a
# CVE tool configured as cve.org (the `independent` default) has no private URL to guard.
PUBLIC_CVE_HOSTS = frozenset({"cve.org", "www.cve.org"})


def cve_tool_host(cve_tool_url: object = None) -> str:
    """The configured CVE tool's host; `https://` is assumed when the scheme is omitted.

    A bare host (`cve.example.org`) leaves `urlparse`'s `netloc` empty, so the
    scheme is filled in first; `hostname` drops any userinfo and port, which a
    URL in the scanned text will not carry.
    """
    raw = str(cve_tool_url or _DEFAULT_CVE_TOOL_URL).strip()
    parsed = urllib.parse.urlparse(raw if "://" in raw else f"https://{raw}")
    return (parsed.hostname or _DEFAULT_CVE_TOOL_HOST).lower()


def cve_tool_url_pattern(cve_tool_url: object = None) -> re.Pattern[str] | None:
    """Match the configured CVE tool host and the URL that follows it; None for the public record."""
    if cve_tool_host(cve_tool_url) in PUBLIC_CVE_HOSTS:
        return None
    return re.compile(re.escape(cve_tool_host(cve_tool_url)) + r"\S*", re.IGNORECASE)


def backend(data: Mapping[str, Any]) -> tuple[str, str | None]:
    """`(backend, note)`; `ValueError` when only `claude_ai_mcp` is left and the body has links."""
    if str(data.get("drafting_backend") or "gmail") == "maildir":
        return "maildir", None
    if data.get("oauth_credentials", True):
        return "oauth_curl", None
    if data.get("body_has_links", True):
        raise ValueError(
            "no oauth_curl credentials and the body has links: the claude_ai_mcp backend would rewrite them; "
            "refresh the OAuth credentials"
        )
    return "claude_ai_mcp", "discouraged: no OAuth credentials and the body has no links"


def choose(data: Mapping[str, Any]) -> dict[str, Any]:
    """The whole choice: Gmail or Maildir first, then the Gmail backend.

    The person's `tools.mail_create.backend` (`user_backend`) wins over the
    project's `mail_create.backend` (`project_backend`), else `gmail`.
    `oauth_credentials` is the `mcp__gmail-plaintext__check_auth` answer.
    """
    decided_by = "default"
    choice = "gmail"
    for key, source in (("user_backend", "user.md"), ("project_backend", "project.md")):
        value = str(data.get(key) or "").strip().lower()
        if value:
            if value not in ("gmail", "maildir"):
                raise ValueError(f"{source}: mail_create.backend {value!r} is neither gmail nor maildir")
            choice, decided_by = value, source
            break
    name, note = backend({**data, "drafting_backend": choice})
    return {"backend": name, "decided_by": decided_by, "note": note}


def anchor(name: str, data: Mapping[str, Any]) -> dict[str, Any]:
    """What `name` attaches the draft by; a falsy value means it cannot attach.

    `oauth_curl` attaches by the Gmail `thread_id`. A report that never reached
    this mailbox (one seen only in the PonyMail archive) has none, so with the
    root `Message-ID` known it threads by header instead: `in_reply_to` and
    `references` both the root, which the `gmail-plaintext` server accepts
    without a `thread_id`. Never `last_message_id`: that is a Gmail API id,
    not an RFC 5322 `Message-ID`.
    """
    if name == "oauth_curl":
        thread_id = data.get("thread_id")
        root = data.get("root_message_id")
        if thread_id or not root:
            return {"thread_id": thread_id}
        return {"in_reply_to": root, "references": root}
    return {
        "claude_ai_mcp": {"reply_to_message_id": data.get("last_message_id")},
        "maildir": {"in_reply_to": data.get("root_message_id")},
    }[name]


def unanchored(name: str, anchor_: Mapping[str, Any]) -> str | None:
    """Why the draft cannot attach to the inbound thread, or None when it can."""
    if all(anchor_.values()):
        return None
    if name == "oauth_curl":
        return "oauth_curl needs thread_id or the root Message-ID to attach to the inbound thread"
    return f"{name} needs {', '.join(anchor_)} to attach to the inbound thread"


def _angle_slot(name: str) -> bool:
    lower = name.lower()
    if lower in _HTML_TAGS:
        return False
    return lower in _KNOWN_SLOTS or any(c in name for c in " _-") or any(c.isupper() for c in name)


def template_markers(text: str) -> list[dict[str, Any]]:
    """Every template marker left in `text`: `{kind: "template-marker", line, text}`, `line` 1-based.

    The inline-addition label and a `HERE ... FOLLOWS` slot are flagged on
    every line. The generic slots (a leading `TODO`, `[ALL CAPS SLOT]`,
    `<Placeholder>`) are skipped on `>`-quoted lines, where the reporter's
    own words are quoted back.
    """
    hits: list[dict[str, Any]] = []
    for number, line in enumerate(text.split("\n"), 1):
        found = [m.group(0) for pattern in (_INLINE_LABEL, _FILL_HERE) for m in pattern.finditer(line)]
        if not _QUOTED.match(line):
            found += [m.group(0).strip() for m in _TODO.finditer(line)]
            found += [m.group(0) for m in _CAPS_SLOT.finditer(line)]
            found += [m.group(0) for m in _ANGLE_SLOT.finditer(line) if _angle_slot(m.group(1))]
        hits.extend({"kind": "template-marker", "line": number, "text": t} for t in found)
    return hits


def strip_inline_labels(text: str) -> str:
    """`text` with every `> **[Inline addition for this report]**` label removed.

    The label marks an augmentation for the reviewer of the proposal; the
    reporter gets the augmentation as plain prose. A label opening a `>` block
    also unquotes the rest of that block, so the augmentation does not read as
    the reporter's own words quoted back; a label alone on its line is dropped
    with the line.
    """
    out: list[str] = []
    in_block = False
    for line in text.split("\n"):
        label = _LABEL_PREFIX.match(line)
        if label:
            in_block = bool(label.group("quote"))
            rest = line[label.end() :]
            if rest.strip():
                out.append(rest)
            continue
        if in_block and _QUOTED.match(line):
            out.append(re.sub(r"^\s*>[ \t]?", "", line))
            continue
        in_block = False
        out.append(line)
    return "\n".join(out)


def scan(
    text: str,
    tracker: str,
    own_names: Iterable[object] = (),
    organization: object = None,
    cve_tool_url: object = None,
) -> list[dict[str, Any]]:
    """Every leak in `text`: `{kind, line, text}`, `line` 1-based or `None`."""
    owner = tracker.split("/")[0]
    hits: list[dict[str, Any]] = []

    def hit(kind: str, pattern: re.Pattern[str]) -> None:
        for number, line in enumerate(text.split("\n"), 1):
            for match in pattern.finditer(line):
                hits.append({"kind": kind, "line": number, "text": match.group(0)})

    hit(
        "tracker-reference",
        re.compile(re.escape(tracker) + r"|\b" + re.escape(owner) + r"#\d+", re.IGNORECASE),
    )
    if (cve_tool := cve_tool_url_pattern(cve_tool_url)) is not None:
        hit("cve-tool-url", cve_tool)
    hit("reopening-phrase", _REOPEN)
    hit("cvss", _CVSS)
    hit("cross-project", _CROSS_PROJECT)
    own = {str(n).lower() for n in own_names}
    if str(organization or "ASF").strip().upper() == "ASF":  # unset fails closed
        names = [n for n in ASF_PROJECTS if n.lower() not in own]
        hit("asf-project", re.compile(r"\b(?:" + "|".join(names) + r")\b"))
    for ref in refs.bare_refs(text):
        hits.append({"kind": "bare-ref", "line": None, "text": ref})
    hits.extend(template_markers(text))
    return hits
