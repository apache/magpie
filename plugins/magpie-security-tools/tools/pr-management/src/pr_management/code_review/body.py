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
"""Steps 7a-8 — compose what gets posted, from findings the agent wrote.

The agent writes the findings (Step 4 shape) and the summary line; everything
else is assembled here: the section order, the blocking / major / smaller
observations layout, the inline-comment set and its anchors, the suggested
reviewers, the conflict and security notes, and the verbatim AI-attribution
footer. Handles are posted as written, so a review notifies the people it
names; only the suggested reviewers stay backtick-quoted, since nothing is
asked of them. `mention_scan` lists the live mentions in a draft.
"""

import json
import re
from importlib import resources
from typing import Any

from . import diff as difflib

_MENTION = re.compile(r"(?<![\w`@./])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:/[A-Za-z0-9_.-]+)?)\b")
_FENCE = re.compile(r"^\s*(```|~~~)")
_CRON = frozenset(
    {"yearly", "annually", "monthly", "weekly", "daily", "hourly", "midnight", "once", "reboot"}
)
_DECORATOR = re.compile(r"^\s*@[A-Za-z_][\w.]*(\(|$)")


def template(name: str) -> str:
    text = (
        resources.files("pr_management.code_review")
        .joinpath("templates", f"{name}.tmpl")
        .read_text(encoding="utf-8")
    )
    return re.sub(r"\A<!--.*?-->\n*", "", text, flags=re.DOTALL)


def _without_contributing_link(text: str) -> str:
    """Drop the "More on how …" line, its link and the spacer before them."""
    return "\n".join(text.rstrip("\n").splitlines()[:-3]).rstrip("\n")


#: The templates' article before the project name, which `footer` fits to the name.
_ARTICLE = re.compile(r"\ban (?=<PROJECT>)")
#: Markdown the footer check ignores, in the body and in the names it pins alike.
_MARKUP = re.compile(r"[>*\[\]()]")


def _article(project: str) -> str:
    """The indefinite article for this name, by the sound of its first letter.

    An initialism (`HBase`, `UIMA`) is read letter by letter; a vowel read as a
    consonant (`Uniffle`, `Usergrid`, `Eureka`, `OneDev`) takes `a`.
    """
    word = (project.split() or [""])[0]
    if word[:2].isupper() and word[:2].isalpha():
        return "an" if word[0] in "AEFHILMNORSX" else "a"
    lower = word.lower()
    if re.match(r"u(ni|[fklrst][aeiou])|eu|ewe|one|once", lower):
        return "a"
    return "an" if lower[:1] in "aeiou" else "a"


def footer(variant: str, project: str, contributing_url: str | None) -> str:
    text = _ARTICLE.sub(f"{_article(project)} ", template(f"footer-{variant}"))
    text = text.replace("<PROJECT>", project)
    if contributing_url:
        return text.replace("<upstream_contributing_docs_url>", contributing_url).rstrip("\n")
    return _without_contributing_link(text)


def _footer_regex(
    variant: str, with_contributing_link: bool = True, project: str | None = None
) -> tuple[re.Pattern[str], list[str]]:
    """The footer as a pattern over the flattened body, and the role of each capture group.

    Without `project`, the article and name slots are captured (`article`, `project`) so
    `verify_footer` can check that every slot names one project with its article.
    """
    raw = template(f"footer-{variant}")
    if not with_contributing_link:
        raw = _without_contributing_link(raw)
    raw = _ARTICLE.sub(" ARTICLESLOT ", raw)
    raw = raw.replace("<PROJECT>", " PROJECTSLOT ")
    raw = raw.replace("<upstream_contributing_docs_url>", " URLSLOT ")
    parts = []
    groups = []
    for word in _MARKUP.sub(" ", raw).split():
        if word == "ARTICLESLOT":
            if project:
                parts.append(re.escape(_article(project)))
            else:
                parts.append(r"(an?)")
                groups.append("article")
        elif word == "PROJECTSLOT":
            if project:
                parts.append(r"\s+".join(re.escape(w) for w in _MARKUP.sub(" ", project).split()))
            else:
                parts.append(r"(\S+(?:\s+\S+){0,3}?)")
                groups.append("project")
        elif word == "URLSLOT":
            parts.append(r"\S+")
        else:
            parts.append(re.escape(word))
    return re.compile(r"\s+".join(parts) + r"\s*$", re.DOTALL), groups


def _slots_agree(match: re.Match[str], groups: list[str]) -> bool:
    """Every name slot holds the same name, and every article fits the name after it."""
    names = {" ".join(match.group(i + 1).split()) for i, role in enumerate(groups) if role == "project"}
    if len(names) > 1:
        return False
    return all(
        match.group(i + 1) == _article(match.group(i + 2))
        for i, role in enumerate(groups)
        if role == "article"
    )


def verify_footer(body: str, variant: str | None = None, project: str | None = None) -> dict[str, Any]:
    """Golden rule 5: does the body end with a verbatim footer (any variant, or the one named)?

    With `project`, the footer must name exactly that project, with its article; without it,
    any name passes as long as the footer names one project throughout, with its article.
    """
    flat = _MARKUP.sub(" ", body)
    variants = (
        [variant] if variant else ["approve", "request-changes", "comment-maintainer", "comment-role-neutral"]
    )
    for name in variants:
        for link in (True, False):
            pattern, groups = _footer_regex(name, link, project)
            match = pattern.search(flat)
            if match and _slots_agree(match, groups):
                return {"footer_present": True, "variant": name, "action": "post"}
    return {"footer_present": False, "variant": None, "action": "block"}


def mention_scan(text: str, allowed: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """Live `@`-mentions outside code spans, fences, decorators and cron aliases."""
    hits = []
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        if _FENCE.match(line):
            inside = not inside
            continue
        if inside or _DECORATOR.match(line):
            continue
        prose = re.sub(r"`[^`]*`", "", line)
        for match in _MENTION.finditer(prose):
            handle = match.group(1)
            if handle.lower() in _CRON or handle.lower() in allowed:
                continue
            hits.append({"handle": handle, "line": number, "text": line.strip()})
    return hits


def pick(spec: str, count: int) -> dict[str, Any]:
    """The inline picker's answer: `A`, `N`, `1,3` (keep), `-2,-3` (drop), `E 2` (edit)."""
    spec = spec.strip()
    every = list(range(1, count + 1))
    if spec.upper() in ("", "A", "ALL"):
        return {"keep": every, "edit": None}
    if spec.upper() in ("N", "NONE"):
        return {"keep": [], "edit": None}
    edit = re.fullmatch(r"[Ee]\s*(\d+)", spec)
    if edit:
        index = int(edit.group(1))
        if not 1 <= index <= count:
            raise ValueError(f"no comment {index}; there are {count}")
        return {"keep": every, "edit": index}
    items = [p.strip() for p in spec.split(",") if p.strip()]
    if items and all(re.fullmatch(r"-\d+", p) for p in items):
        drop = {int(p[1:]) for p in items}
        bad = sorted(d for d in drop if not 1 <= d <= count)
        if bad:
            raise ValueError(f"no comment {bad[0]}; there are {count}")
        return {"keep": [i for i in every if i not in drop], "edit": None}
    if items and all(p.isdigit() for p in items):
        keep = sorted({int(p) for p in items})
        bad = [k for k in keep if not 1 <= k <= count]
        if bad:
            raise ValueError(f"no comment {bad[0]}; there are {count}")
        return {"keep": keep, "edit": None}
    raise ValueError(f"cannot read the picker answer {spec!r}: use A, N, 1,3, -2 or E 2")


def _where(finding: dict[str, Any]) -> str:
    line = finding.get("line")
    return f"`{finding['file']}:{line}`" if line else f"`{finding.get('file') or 'general'}`"


def _reviewer_names(reviewers: object) -> str:
    """The adversarial reviewers as prose: a list from the tool path, or one name."""
    if isinstance(reviewers, (list, tuple)):
        names = [str(r) for r in reviewers if str(r).strip()]
        if len(names) > 1:
            return ", ".join(names[:-1]) + " and " + names[-1]
        return names[0] if names else "the adversarial reviewer"
    return str(reviewers) if reviewers else "the adversarial reviewer"


def _title(finding: dict[str, Any]) -> str:
    return str(finding.get("rule_id") or finding.get("category") or "Finding").strip()


def _text(finding: dict[str, Any]) -> str:
    """What the finding asks for: its explanation and its suggestion, else its rule."""
    parts = [str(finding.get(key) or "").strip() for key in ("explanation", "suggestion")]
    return " ".join(part for part in parts if part) or _title(finding)


def _block(finding: dict[str, Any], prefix: str) -> str:
    return f"### {prefix}{_title(finding)} ({_where(finding)})\n\n{_details(finding)}".rstrip()


def _details(finding: dict[str, Any], excerpt: bool = True) -> str:
    """The quoted rule, excerpt, explanation, suggestion block and attribution of a finding."""
    lines: list[str] = []
    if finding.get("quoted_rule"):
        lines += ["> " + q for q in str(finding["quoted_rule"]).strip().splitlines()] + [""]
    if excerpt and finding.get("excerpt"):
        lines += ["```text", str(finding["excerpt"]).rstrip(), "```", ""]
    if finding.get("explanation") or finding.get("suggestion"):
        lines += [_text(finding), ""]
    if finding.get("suggestion_block"):
        lines += ["```suggestion", str(finding["suggestion_block"]).rstrip(), "```", ""]
    if finding.get("source") in ("adversarial", "both"):
        lines += [
            "*Flagged by both the primary and adversarial reviewers.*"
            if finding["source"] == "both"
            else f"*Flagged by {_reviewer_names(finding.get('reviewers'))} (adversarial review); cross-checked.*",
            "",
        ]
    return "\n".join(lines).rstrip()


def compose(
    *,
    summary: str,
    findings: list[dict[str, Any]],
    inline_kept: list[int],
    footer_text: str,
    reviewers: list[dict[str, Any]] | None = None,
    conflict_note: str | None = None,
    security_note: str | None = None,
) -> str:
    """The review body, in the template's section order; empty sections are omitted."""
    anchored = [i for i, f in enumerate(findings, start=1) if f.get("line")]
    inline_set = {anchored[k - 1] for k in inline_kept if 0 < k <= len(anchored)}
    parts = []
    if security_note:
        parts.append(security_note.strip())
    parts.append(summary.strip())
    if conflict_note:
        parts.append(conflict_note)
    blocking = [f for f in findings if f.get("severity") == "blocking"]
    major = [f for f in findings if f.get("severity") == "major"]
    smaller = [(i, f) for i, f in enumerate(findings, start=1) if f.get("severity") in ("minor", "nit")]
    parts += [_block(f, "Blocking — ") for f in blocking]
    parts += [_block(f, "") for f in major]
    folded = [f for i, f in smaller if i not in inline_set]
    inline_smaller = [f for i, f in smaller if i in inline_set]
    if folded or inline_smaller:
        bullets = [f"- {_where(f)} — {_text(f)}" for f in folded]
        if inline_smaller:
            bullets.append("- See inline comments on " + ", ".join(_where(f) for f in inline_smaller) + ".")
        parts.append("### Smaller observations\n\n" + "\n".join(bullets))
    if reviewers:
        rows = [f"- `@{r['login']}` — {r['reason']}" for r in reviewers]
        parts.append(
            "### Worth a second look from\n\nFolks with the most context on these paths:\n\n"
            + "\n".join(rows)
            + "\n\nNone of them have been notified — asking any of them for an\nextra pass is the maintainer's call, "
            "and optional."
        )
    parts.append(footer_text)
    return "\n\n".join(p for p in parts if p)


def inline_comments(
    findings: list[dict[str, Any]],
    kept: list[int],
    files: list[difflib.DiffFile],
) -> dict[str, Any]:
    """The picked comments as review threads (line/side), and the ones the diff cannot anchor."""
    anchored = [f for f in findings if f.get("line")]
    threads, unanchorable = [], []
    for index in kept:
        if not 0 < index <= len(anchored):
            continue
        finding = anchored[index - 1]
        spot = difflib.anchor(
            files, str(finding["file"]), int(finding["line"]), str(finding.get("side") or "RIGHT")
        )
        # The comment stands alone on the diff: give it the finding's full
        # text, as the body would, not just the rule it names. The excerpt is
        # the line it sits on, so it is left out.
        text = str(
            finding.get("comment") or f"**{_title(finding)}**\n\n{_details(finding, excerpt=False)}"
        ).strip()
        if spot is None:
            unanchorable.append({"index": index, "file": finding["file"], "line": finding["line"]})
            continue
        threads.append(
            {
                "path": spot["path"],
                "line": spot["line"],
                "side": spot["side"],
                "body": text,
                "position": spot["position"],
            }
        )
    return {"threads": threads, "unanchorable": unanchorable}


def review_payload(head_sha: str | None, disposition: str, body: str, threads: list[dict[str, Any]]) -> str:
    """The `POST repos/<repo>/pulls/<N>/reviews` document for a review, inline threads included.

    The REST endpoint names the repository in its path, so the public-surface scrub can see
    which repository a review goes to; a GraphQL mutation addresses a node id and cannot show it.
    `commit_id` pins the review to the head that was read, when the read carries it.
    """
    payload: dict[str, Any] = {"event": disposition, "body": body}
    if head_sha:
        payload["commit_id"] = head_sha
    if threads:
        payload["comments"] = [
            {"path": t["path"], "line": t["line"], "side": t["side"], "body": t["body"]} for t in threads
        ]
    return json.dumps(payload, indent=2, ensure_ascii=False)
