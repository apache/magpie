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
"""Parse ``<project-config>/privacy-llm.md`` into structured records.

The parser is deliberately permissive about whitespace and comment
placement — adopters customise the file by hand and the framework
should not reject minor formatting variations. It IS strict about
the structural anchors (`## Currently configured LLM stack`,
`## Approved third-party endpoints (opt-in)`) — those are the
contract surfaces the gate-check relies on, and a typo there is
worth surfacing.
"""

import dataclasses
import os
import pathlib
import re
import urllib.parse

from checker.layers import config_layers

# Section-heading anchors the parser keys off. Matching is
# case-insensitive on the heading text but the leading `## ` is
# required.
_HEADING_LLM_STACK = "currently configured llm stack"
_HEADING_OPT_IN = "approved third-party endpoints (opt-in)"

# Default lookup path when no `--config` / env var is supplied.
DEFAULT_CONFIG_FILENAME = "privacy-llm.md"
ENV_CONFIG_PATH = "PRIVACY_LLM_CONFIG"

# The standard adopter location is `<project-config>/privacy-llm.md`, and
# `<project-config>` resolves per file, personal first (`layers.py`): the
# personal layer (`.apache-magpie-local/` in an adopted repository,
# `<git-common-dir>/apache-magpie/` otherwise, then a legacy in-tree
# `.apache-magpie-local/`), then the committed `.apache-magpie-overrides/`.
#
# `.apache-magpie/` is deliberately NOT looked in: it is the gitignored
# framework snapshot, replaced wholesale by `/magpie-setup update`, and the
# framework ships no `privacy-llm.md` at its root, so nothing legitimate
# lives there. Earlier versions looked there and in the overrides only,
# which meant the `privacy-llm.md` that `setup-privacy-llm` writes to the
# personal layer was never read. Dropping a location can only make the
# gate stop (no config found) rather than pass.


@dataclasses.dataclass(frozen=True)
class LLMEntry:
    """One row from the *Currently configured LLM stack* section.

    ``raw`` is the verbatim bullet text (post-`- ` strip) for use in
    error messages. ``url`` is one http(s) URL of the bullet (a bullet
    with several gives one entry for each); for entries that
    only name a provider without a URL (e.g. ``Claude Code``) it is
    ``None``. ``readable`` is ``False`` for a line of the section that is
    no list entry; the check approves none of those.
    """

    raw: str
    url: str | None
    readable: bool = True


@dataclasses.dataclass(frozen=True)
class OptInEntry:
    """One opt-in third-party endpoint declaration.

    ``name`` is the top-level bullet text. ``data_residency`` and
    ``approved_by`` are the values from the matching sub-bullets if
    present; ``None`` if absent. The gate-check considers the entry
    valid only when both sub-bullets carry non-placeholder values.
    """

    name: str
    data_residency: str | None
    approved_by: str | None


@dataclasses.dataclass(frozen=True)
class ParsedConfig:
    """The parser's output."""

    path: pathlib.Path
    llm_stack: list[LLMEntry]
    opt_in: list[OptInEntry]


def locate_config_path(explicit: str | None = None) -> pathlib.Path:
    """Resolve the config path: ``--config`` → env → default lookup.

    Default lookup walks the config layers (``layers.config_layers``) of
    the current working directory. Returns the first existing file;
    raises :class:`FileNotFoundError` if none exists, with the list
    of paths tried.
    """
    if explicit:
        return pathlib.Path(explicit).expanduser()
    if env_path := os.environ.get(ENV_CONFIG_PATH):
        return pathlib.Path(env_path).expanduser()
    cwd = pathlib.Path.cwd()
    candidates = [layer / DEFAULT_CONFIG_FILENAME for layer in config_layers(cwd)]
    for c in candidates:
        if c.is_file():
            return c
    tried = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        f"No privacy-llm config found. Tried: {tried}. Set ${ENV_CONFIG_PATH} or pass --config <path>."
    )


def _strip_html_comments(text: str) -> str:
    """Drop HTML-comment blocks. Adopters often leave the template's
    instructional comments in place; the parser should treat the
    bullet structure as ground truth."""
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def _section(lines: list[str], heading_lc: str) -> list[str]:
    """Return the lines under the named ``## <heading>`` until the
    next ``## `` heading (or end of file). Returns ``[]`` if the
    section is not present."""
    out: list[str] = []
    in_section = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            current = stripped[3:].strip().lower()
            if current == heading_lc:
                in_section = True
                continue
            if in_section:
                # Hit the next H2 — stop.
                break
        if in_section:
            out.append(line)
    return out


def _parse_llm_stack(section_lines: list[str]) -> list[LLMEntry]:
    """Each list entry in the section becomes one ``LLMEntry``.

    Every Markdown list marker counts (``-``, ``*``, ``+``, ``1.``). An
    indented line below an entry continues it. Each further URL of an entry
    becomes one more ``LLMEntry``, so every host is checked. A heading without
    a URL is skipped; a ``#`` does not comment an entry out. Any other text
    is kept as an unreadable entry: skipping it would approve a stack with
    an LLM nobody looked at.
    """
    entries: list[LLMEntry] = []
    current: str | None = None
    for raw_line in section_lines:
        line = raw_line.rstrip()
        if not line.strip():
            continue
        m = re.match(r"\s*(?:[-*+]|\d+[.)])\s+(.+)$", line)
        text = m.group(1).strip() if m else line.strip()
        urls = _urls(text)
        # A heading between the entries; one behind a list marker or with a URL is an entry.
        if not m and not urls and re.match(r"#{1,6}(?:\s|$)", text):
            current = None
            continue
        # Skip the literal placeholder/example entry from the template.
        if _is_none_note(text):
            continue
        if m:
            current = text
            entries.extend(LLMEntry(raw=text, url=url) for url in urls or [None])
        elif current is not None and line[0].isspace():
            entries.extend(LLMEntry(raw=f"{current} {text}", url=url) for url in urls)
        else:
            current = None
            entries.append(LLMEntry(raw=text, url=urls[0] if urls else None, readable=False))
    return entries


def _is_none_note(text: str) -> bool:
    """The template's ``(none …)`` / ``(default …)`` note, and nothing beside it."""
    return text.startswith(("(none", "(default")) and text.endswith(")") and _first_url(text) is None


def _parse_opt_in(section_lines: list[str]) -> list[OptInEntry]:
    """Top-level ``- <name>`` bullets become entries; their indented
    sub-bullets supply *Data-residency contract* and *Approved-by*."""
    entries: list[OptInEntry] = []
    current_name: str | None = None
    data_residency: str | None = None
    approved_by: str | None = None

    def flush() -> None:
        nonlocal current_name, data_residency, approved_by
        if current_name is not None:
            entries.append(
                OptInEntry(
                    name=current_name,
                    data_residency=data_residency,
                    approved_by=approved_by,
                )
            )
        current_name = None
        data_residency = None
        approved_by = None

    for raw_line in section_lines:
        line = raw_line.rstrip()
        # Top-level bullet: zero or one leading space, then `- `.
        m_top = re.match(r"^-\s+(.+)$", line)
        if m_top:
            flush()
            text = m_top.group(1).strip()
            if text.startswith("(none") or text.startswith("(default"):
                continue
            current_name = text
            continue
        # Sub-bullet: 2+ spaces then `- `.
        m_sub = re.match(r"^\s{2,}-\s+(.+)$", line)
        if m_sub and current_name is not None:
            sub_text = m_sub.group(1).strip()
            lc = sub_text.lower()
            if lc.startswith("data-residency contract"):
                data_residency = sub_text.split(":", 1)[1].strip() if ":" in sub_text else ""
            elif lc.startswith("approved-by"):
                approved_by = sub_text.split(":", 1)[1].strip() if ":" in sub_text else ""
    flush()
    return entries


def _first_url(text: str) -> str | None:
    """Return the first http(s) URL in ``text``, or ``None``.

    The regex is intentionally simple — adopter configs name URLs
    in clear unambiguous form. We do not try to extract URLs from
    inside markdown link syntax; if the adopter writes
    ``[label](URL)`` we still match the bare URL.
    """
    urls = _urls(text)
    return urls[0] if urls else None


def _urls(text: str) -> list[str]:
    """Every http(s) URL in ``text``, in order."""
    return [url.rstrip(".,;:") for url in re.findall(r"https?://[^\s)>]+", text, re.IGNORECASE)]


def parse_config(path: pathlib.Path) -> ParsedConfig:
    """Parse the file at ``path`` into a :class:`ParsedConfig`."""
    raw = path.read_text(encoding="utf-8")
    raw = _strip_html_comments(raw)
    lines = raw.splitlines()
    llm_stack_section = _section(lines, _HEADING_LLM_STACK)
    opt_in_section = _section(lines, _HEADING_OPT_IN)
    return ParsedConfig(
        path=path,
        llm_stack=_parse_llm_stack(llm_stack_section),
        opt_in=_parse_opt_in(opt_in_section),
    )


def host_of(url: str) -> str | None:
    """Lowercase host of ``url``, or ``None`` if unparsable."""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return None
    if not parsed.hostname:
        return None
    return parsed.hostname.lower()
