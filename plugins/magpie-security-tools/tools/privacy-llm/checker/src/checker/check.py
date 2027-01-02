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
"""``privacy-llm-check`` — verify the active LLM stack is approved.

Exit codes:

- ``0`` — every entry in the *Currently configured LLM stack*
  section is approved per the rules in
  ``tools/privacy-llm/models.md``.
- ``1`` — at least one entry is unapproved (or the config file is
  missing values an opt-in entry needs); the stderr explanation
  names the offending entries.
- ``2`` — the config file could not be located or parsed.

Skills shell out to this command at Step 0 (pre-flight) when they
may read ``<private-list>`` content. The wiring contract is in
``tools/privacy-llm/wiring.md``.
"""

import argparse
import dataclasses
import ipaddress
import re
import sys
import urllib.parse

from checker.config import (
    LLMEntry,
    OptInEntry,
    ParsedConfig,
    _first_url,
    locate_config_path,
    parse_config,
)

# Hosts that resolve to "local-only inference" — not over the wire.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# ``*.apache.org`` hosts that are explicitly NOT default-approved for
# foundation private data, despite matching the apache.org rule below.
# The blanket apache.org approval assumes infra-level ASF governance;
# these endpoints do not meet it and are carved out by name. See
# ``tools/privacy-llm/models.md`` — "Carve-outs from the apache.org rule".
_APACHE_ORG_CARVE_OUTS = {
    "llm.apache.org": (
        "LLMAO pilot: serves self-hosted models from rented third-party GPU "
        "hardware (Vast.ai, RunPod), and its operators state that pilot traffic "
        "must be treated as visible to llmao admins — public and "
        "project-internal material only, no credentials or embargoed work"
    ),
}

# The always-approved Claude Code entry, case-insensitive. Adopters may
# write "Claude Code (the agent ...)" or "Claude Code itself" or just
# "Claude Code". The note may use only these words, which say nothing about
# where the data goes: an entry that also names a provider, a gateway or a
# host is another LLM hop, and no list of those could be complete.
_CLAUDE_CODE_MATCH = "claude code"
_CLAUDE_CODE_NOTE_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "this",
        "that",
        "it",
        "its",
        "itself",
        "is",
        "are",
        "what's",
        "which",
        "we",
        "our",
        "my",
        "i",
        "your",
        "for",
        "of",
        "in",
        "on",
        "by",
        "to",
    }
    | {"claude", "code", "anthropic", "anthropic's", "opus", "sonnet", "haiku", "fable"}
    | {"agent", "assistant", "cli", "coding", "harness", "instance", "session", "tool"}
    | {
        "run",
        "runs",
        "running",
        "drive",
        "drives",
        "driving",
        "execute",
        "executes",
        "executing",
        "invoke",
        "invokes",
        "invoking",
        "use",
        "used",
        "using",
    }
    | {"apache", "framework", "framework's", "magpie", "magpie's", "project", "project's", "skill", "skills"}
    | {
        "all",
        "always",
        "default",
        "default-approved",
        "approved",
        "main",
        "only",
        "present",
        "primary",
        "llm",
        "model",
    }
)
# A model with its version; any other number could be a host or a port.
_CLAUDE_MODEL_RE = re.compile(r"\b(opus|sonnet|haiku|fable)[ -]\d+(?:\.\d+)?(?![\w:]|\.\d)")
# What may stand between those words.
_CLAUDE_CODE_NOTE_RE = re.compile(r"[a-z]+(?:['-][a-z]+)*|[\s*_`()\[\],.;:\u2013\u2014\u2026-]")


@dataclasses.dataclass(frozen=True)
class Verdict:
    """The check result for one ``LLMEntry``."""

    entry: LLMEntry
    approved: bool
    reason: str


def _is_plain_claude_code(raw: str) -> bool:
    """Whether ``raw`` names Claude Code and nothing else."""
    text = _CLAUDE_MODEL_RE.sub(r"\1", raw.lower().replace("\u2019", "'"))
    if _CLAUDE_CODE_MATCH not in text or _CLAUDE_CODE_NOTE_RE.sub("", text):
        return False
    return all(
        token in _CLAUDE_CODE_NOTE_WORDS for token in _CLAUDE_CODE_NOTE_RE.findall(text) if token[0].isalpha()
    )


def _approve_by_default_rules(entry: LLMEntry) -> Verdict | None:
    """Return a verdict if the entry matches a default-approved rule;
    otherwise ``None`` (the caller falls back to the opt-in match)."""
    if entry.url is None and _is_plain_claude_code(entry.raw):
        return Verdict(entry, True, "Claude Code itself (default-approved)")
    if entry.url is not None:
        host, err = _validate_url(entry.url)
        if host is None:
            return Verdict(entry, False, err or f"unparsable URL host in {entry.url!r}")
        if host in _LOCAL_HOSTS:
            return Verdict(entry, True, f"local-only inference at {host} (default-approved)")
        if host in _APACHE_ORG_CARVE_OUTS:
            return Verdict(
                entry,
                False,
                f"{host} is carved out of the *.apache.org default approval "
                f"({_APACHE_ORG_CARVE_OUTS[host]}); declare it as an opt-in "
                f"entry if the PMC accepts the residency terms",
            )
        if host.endswith(".apache.org") or host == "apache.org":
            return Verdict(entry, True, f"*.apache.org-hosted endpoint at {host} (default-approved)")
    return None


def _approve_by_opt_in(entry: LLMEntry, opt_in: list[OptInEntry]) -> Verdict:
    """Match ``entry`` against the adopter's opt-in registry.

    A match requires either:
    - the opt-in entry's ``name`` carries a valid URL or a leading hostname,
      and that host equals the host of the entry's URL exactly, OR
    - the opt-in entry's ``name`` carries no URL or leading hostname, and it
      (or its short name) matches whole words in the entry's non-URL text
      (case-insensitive).

    An opt-in entry that names a URL or host never matches an entry without a
    URL, and an opt-in carrying an invalid URL never falls back to name-only
    matching.

    A *valid* match additionally requires the opt-in entry to carry
    a non-empty ``Data-residency contract`` and ``Approved-by`` line.
    """
    if entry.url is not None:
        entry_host, err = _validate_url(entry.url)
        if entry_host is None:
            return Verdict(entry, False, err or f"unparsable URL host in {entry.url!r}")
    else:
        entry_host = None
    for opt in opt_in:
        opt_url = _first_url(opt.name)
        opt_host = _extract_opt_in_host(opt.name)
        if opt_host is not None:
            # Host-bound opt-in: the same exact-host rule check_endpoint() applies.
            if entry_host is None or entry_host != opt_host:
                continue
        elif opt_url is not None:
            # Opt-in declared a URL that failed validation — never degrade to name-only.
            continue
        else:
            if not _name_matches_description(opt.name, entry.raw):
                continue
        if not opt.data_residency:
            return Verdict(
                entry,
                False,
                f"opt-in entry {opt.name!r} matches but is missing the 'Data-residency contract' sub-bullet",
            )
        if not opt.approved_by or _is_placeholder(opt.approved_by):
            return Verdict(
                entry,
                False,
                f"opt-in entry {opt.name!r} matches but the 'Approved-by' "
                f"sub-bullet is missing or still has placeholder text "
                f"({opt.approved_by!r}); a member of the project's governing body must sign off.",
            )
        return Verdict(entry, True, f"opt-in entry {opt.name!r} (data-residency + approved-by present)")
    return Verdict(
        entry,
        False,
        "no default-approval rule matches and no opt-in entry was declared "
        "for this LLM. Add an entry under 'Approved third-party endpoints "
        "(opt-in)' with a Data-residency contract line and an Approved-by "
        "sign-off, or remove this LLM from the active stack.",
    )


def _shortname(name_lc: str) -> str:
    """Heuristic: take the leading word(s) before the first ``—`` /
    ``-`` / ``,`` / ``(`` so that ``aws bedrock — eu-central-1``
    matches a stack bullet that just says ``aws bedrock``.

    ``:`` is not a separator, so a URL-shaped name is kept whole."""
    for sep in (" — ", " - ", ",", "("):
        if sep in name_lc:
            return name_lc.split(sep, 1)[0].strip()
    return name_lc


def _is_placeholder(text: str) -> bool:
    """Recognise the template's placeholder forms so we don't accept
    them as valid sign-off."""
    lc = text.lower().strip()
    if not lc:
        return True
    return any(
        marker in lc for marker in ("<pmc-member-initials>", "<initials>", "<yyyy-mm-dd>", "yyyy-mm-dd")
    )


def check_stack(config: ParsedConfig) -> list[Verdict]:
    """Run every default-approval rule, falling back to the opt-in
    registry. Returns one :class:`Verdict` per LLM stack entry."""
    out: list[Verdict] = []
    for entry in config.llm_stack:
        if not entry.readable:
            reason = (
                "not a list entry, so it cannot be checked; write each LLM as its own `- ` line, "
                "and put notes in an HTML comment"
            )
            out.append(Verdict(entry, False, reason))
            continue
        v = _approve_by_default_rules(entry)
        if v is None:
            v = _approve_by_opt_in(entry, config.opt_in)
            if not v.approved and entry.url is None and _CLAUDE_CODE_MATCH in entry.raw.lower():
                hint = (
                    " Only Claude Code itself is approved by default: if this entry is nothing more, write it as "
                    "`- Claude Code` and put the note in an HTML comment; give any other LLM its own `- ` line."
                )
                v = dataclasses.replace(v, reason=v.reason + hint)
        out.append(v)
    return out


_HOSTNAME_LABEL_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?$")


def _is_valid_hostname(token: str) -> bool:
    """Validate that candidate token is a genuine hostname.

    Rejects tokens containing userinfo (@), fragments (#), path slashes (/),
    version numbers (all-numeric dot-separated segments like 3.5, 4.0, 1.0.0),
    TLDs without ASCII alphabetical characters, or invalid label syntax.
    """
    if not token or len(token) > 253:
        return False
    if any(c in token for c in ("@", "#", "/", ":", "?")):
        return False
    labels = token.split(".")
    if len(labels) < 2:
        return False
    # Reject tokens where all dot-separated segments are purely numeric
    if all(lbl.isdigit() for lbl in labels):
        return False
    # Require at least one ASCII alphabetical character in top-level domain / rightmost label
    if not any(c.isascii() and c.isalpha() for c in labels[-1]):
        return False
    # Require valid hostname label syntax for each label
    for lbl in labels:
        if not lbl or len(lbl) > 63:
            return False
        if not _HOSTNAME_LABEL_RE.match(lbl):
            return False
    return True


def _is_valid_endpoint_host(host: str, *, bracketed: bool) -> bool:
    """Validate an extracted URL host token (IPv6, IPv4, or RFC-1123 hostname)."""
    if not host or not host.isascii() or "%" in host:
        return False
    if bracketed:
        try:
            addr = ipaddress.IPv6Address(host)
        except ValueError:
            return False
        return addr.scope_id is None
    try:
        ipaddress.IPv4Address(host)
        return True
    except ValueError:
        pass
    if "." in host:
        return _is_valid_hostname(host)
    return len(host) <= 63 and bool(_HOSTNAME_LABEL_RE.match(host)) and any(c.isalpha() for c in host)


def _validate_url(url: str) -> tuple[str | None, str | None]:
    """Validate an HTTP(S) endpoint URL and return ``(normalized_host, error)``.

    Rejects fragments, userinfo, whitespace/control characters (which
    ``urllib.parse.urlsplit`` would otherwise strip), backslashes or
    percent-encoding in the authority (WHATWG vs RFC-3986 parser-confusion
    vectors), invalid or out-of-range ports, non-HTTP(S) schemes, and
    malformed hosts.
    """
    # Check fragments before whitespace so URLs like '...#claude code'
    # report the fragment violation directly.
    if "#" in url:
        return None, f"endpoint URL must not contain a fragment: {url!r}"

    if any(c.isspace() or ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in url):
        return None, f"endpoint URL denied (whitespace or control characters): {url!r}"

    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as err:
        return None, f"unparsable URL {url!r}: {err}"

    if not parsed.scheme or not parsed.netloc:
        return None, f"invalid URL (missing scheme or host): {url!r}"

    if parsed.scheme.lower() not in ("http", "https"):
        return None, f"unsupported URL scheme {parsed.scheme!r} in {url!r}"

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None, f"endpoint URL must not contain userinfo: {url!r}"

    netloc = parsed.netloc
    if "\\" in netloc or "%" in netloc:
        return None, f"endpoint URL denied (malformed authority): {url!r}"

    if netloc.startswith("["):
        close = netloc.find("]")
        if close == -1:
            return None, f"endpoint URL denied (malformed IPv6 host): {url!r}"
        raw_host = netloc[1:close]
        rest = netloc[close + 1 :]
        bracketed = True
    else:
        if "[" in netloc or "]" in netloc:
            return None, f"endpoint URL denied (malformed authority): {url!r}"
        raw_host, sep, port_part = netloc.partition(":")
        rest = f"{sep}{port_part}"
        bracketed = False

    if rest:
        if not rest.startswith(":"):
            return None, f"endpoint URL denied (malformed authority): {url!r}"
        port_str = rest[1:]
        if not port_str or not port_str.isascii() or not port_str.isdigit():
            return None, f"endpoint URL denied (invalid port): {url!r}"
        port_num = int(port_str)
        if not (1 <= port_num <= 65535):
            return None, f"endpoint URL denied (port out of range): {url!r}"

    host = raw_host.lower()
    if not _is_valid_endpoint_host(host, bracketed=bracketed):
        return None, f"endpoint URL denied (invalid host {host!r}): {url!r}"

    if bracketed:
        host = str(ipaddress.IPv6Address(host))
    return host, None


def _extract_opt_in_host(name: str) -> str | None:
    """Extract destination hostname from an opt-in entry name.

    Recognises valid HTTP(S) URLs (https://api.example.com/v1) and bare
    hostnames at the start of the entry (api.example.com (Provider)).
    Returns None for name-only opt-ins (e.g. 'TypeSafe — Jev API',
    'AWS Bedrock', '3.5 Sonnet (AWS Bedrock)') or entries whose URL fails
    validation.
    """
    url = _first_url(name)
    if url is not None:
        host, _err = _validate_url(url)
        return host

    # Hyphens are not separators here: they are legal inside hostname labels
    # (``bedrock-runtime.eu-central-1.amazonaws.com``).
    first_token = re.split(r"[\s—,(:]+", name.strip())[0]
    if _is_valid_hostname(first_token):
        return first_token.lower()
    return None


_URL_IN_TEXT_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://\S+")


def _name_matches_description(opt_name: str, raw_desc: str) -> bool:
    """Match a name-only opt-in against the provider description.

    URLs are stripped from the description first, and the opt-in name (or its
    short name) must appear as whole words. Otherwise a short opt-in name such
    as ``AI (internal)`` would match inside ``https://api.typesafe.ai/...`` and
    approve a provider nobody opted in to.
    """
    desc_lc = _URL_IN_TEXT_RE.sub(" ", raw_desc).strip().lower()
    if not desc_lc:
        return False
    name_lc = opt_name.lower().strip()
    for candidate in (name_lc, _shortname(name_lc)):
        if candidate and re.search(rf"(?<!\w){re.escape(candidate)}(?!\w)", desc_lc):
            return True
    return False


def _approve_endpoint_by_opt_in(
    entry: LLMEntry,
    ep_host: str,
    opt_in: list[OptInEntry],
    *,
    default_endpoint: str | None = None,
    raw_desc: str | None = None,
) -> Verdict:
    """Match endpoint against opt-in entries.

    For URL opt-in entries: requires exact validated host match.
    For name-only opt-in entries: matches only if endpoint matches default_endpoint
    and the provider name matches the opt-in entry name.
    """
    for opt in opt_in:
        opt_url = _first_url(opt.name)
        opt_host = _extract_opt_in_host(opt.name)
        matched = False

        if opt_host is not None:
            if ep_host == opt_host:
                matched = True
        elif opt_url is not None:
            # Opt-in declared a URL that failed validation — never degrade to name-only.
            continue
        else:
            # Name-only opt-in: matches only if endpoint is the default endpoint
            if default_endpoint is not None:
                def_host, _err = _validate_url(default_endpoint)
                if def_host is not None and ep_host == def_host:
                    matched = _name_matches_description(opt.name, raw_desc or "")

        if not matched:
            continue

        if not opt.data_residency:
            return Verdict(
                entry,
                False,
                f"opt-in entry {opt.name!r} matches but is missing the 'Data-residency contract' sub-bullet",
            )
        if not opt.approved_by or _is_placeholder(opt.approved_by):
            return Verdict(
                entry,
                False,
                f"opt-in entry {opt.name!r} matches but the 'Approved-by' "
                f"sub-bullet is missing or still has placeholder text "
                f"({opt.approved_by!r}); a member of the project's governing body must sign off.",
            )
        return Verdict(entry, True, f"opt-in entry {opt.name!r} (data-residency + approved-by present)")

    return Verdict(
        entry,
        False,
        f"third-party endpoint {entry.url} denied: no opt-in entry was declared "
        f"with matching host in <project-config>/privacy-llm.md",
    )


def check_endpoint(
    endpoint: str,
    config: ParsedConfig | None = None,
    *,
    default_endpoint: str | None = None,
    raw_desc: str | None = None,
) -> Verdict:
    """Verify whether a single outbound LLM endpoint URL is approved.

    Checks default-approval rules (e.g. localhost, *.apache.org), falling back
    to host-bound opt-in entries in ``<project-config>/privacy-llm.md``.
    URLs containing userinfo or fragments are strictly rejected. The free-text
    Claude Code rule does not apply to endpoint URL checks.
    """
    desc = raw_desc if raw_desc is not None else endpoint
    entry = LLMEntry(raw=desc, url=endpoint)

    # 1. URL validation: reject userinfo, fragments, or malformed URLs
    ep_host, err = _validate_url(endpoint)
    if ep_host is None:
        return Verdict(entry, False, err or f"unparsable URL host in {endpoint!r}")

    # 2. Default rules for URL-only check (no Claude Code free-text rule!)
    if ep_host in _LOCAL_HOSTS:
        return Verdict(entry, True, f"local-only inference at {ep_host} (default-approved)")
    if ep_host in _APACHE_ORG_CARVE_OUTS:
        return Verdict(
            entry,
            False,
            f"{ep_host} is carved out of the *.apache.org default approval "
            f"({_APACHE_ORG_CARVE_OUTS[ep_host]}); declare it as an opt-in "
            f"entry if the PMC accepts the residency terms",
        )
    if ep_host.endswith(".apache.org") or ep_host == "apache.org":
        return Verdict(entry, True, f"*.apache.org-hosted endpoint at {ep_host} (default-approved)")

    # 3. Locate and parse config if not passed
    if config is None:
        try:
            path = locate_config_path()
        except FileNotFoundError as err:
            return Verdict(
                entry,
                False,
                f"Third-party endpoint {endpoint} denied (no privacy-llm config found): {err}",
            )
        try:
            config = parse_config(path)
        except Exception as err:
            return Verdict(
                entry,
                False,
                f"Failed to parse privacy-llm config at {path}: {err}",
            )

    return _approve_endpoint_by_opt_in(
        entry,
        ep_host,
        config.opt_in,
        default_endpoint=default_endpoint,
        raw_desc=raw_desc,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="privacy-llm-check",
        description=(
            "Verify every entry in <project-config>/privacy-llm.md's "
            "'Currently configured LLM stack' is approved per "
            "tools/privacy-llm/models.md."
        ),
    )
    parser.add_argument(
        "--config",
        default=None,
        help=(
            "Path to the privacy-llm.md config. Default: "
            "$PRIVACY_LLM_CONFIG, then privacy-llm.md in the personal "
            "config layer (<cwd>/.apache-magpie-local/ when the repository "
            "adopted Magpie, <git-common-dir>/apache-magpie/ otherwise, "
            "then a legacy <cwd>/.apache-magpie-local/), then "
            "<cwd>/.apache-magpie-overrides/privacy-llm.md."
        ),
    )
    parser.add_argument(
        "--reads-private-list",
        action="store_true",
        help=(
            "Set this when the calling skill may read <private-list> "
            "content. The check itself is the same — the flag just "
            "tells the user via the printed banner why the gate is firing."
        ),
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="On approval, print nothing. On rejection, print stderr only.",
    )
    args = parser.parse_args(argv)

    try:
        path = locate_config_path(args.config)
    except FileNotFoundError as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        cfg = parse_config(path)
    except OSError as e:
        print(f"{path}: {e}", file=sys.stderr)
        return 2

    verdicts = check_stack(cfg)
    if not verdicts:
        print(
            f"{path}: 'Currently configured LLM stack' is empty — at least "
            f"one entry (typically 'Claude Code') is required.",
            file=sys.stderr,
        )
        return 1

    bad = [v for v in verdicts if not v.approved]
    if not bad:
        if not args.quiet:
            banner = "privacy-llm-check: every active-stack entry is approved" + (
                " (skill reads <private-list>)" if args.reads_private_list else ""
            )
            print(banner)
            for v in verdicts:
                print(f"  ✓ {v.entry.raw}  —  {v.reason}")
        return 0

    print(
        f"privacy-llm-check: {len(bad)} of {len(verdicts)} "
        f"active-stack entr{'y is' if len(bad) == 1 else 'ies are'} not approved.",
        file=sys.stderr,
    )
    for v in verdicts:
        marker = "✓" if v.approved else "✗"
        print(f"  {marker} {v.entry.raw}  —  {v.reason}", file=sys.stderr)
    print(
        f"\nFix: edit {path} per tools/privacy-llm/models.md.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
