# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""JIRA REST bridge for the issue-* skill family: `jira-bridge <subcommand> [args]`.

Read subcommands:
  search <JQL> [--limit N]                    run a JQL query, emit matching issues
  issue <KEY>                                 one issue's full state
  projects                                    the projects at the configured tracker URL

Write subcommands:
  comment <KEY> --body-file <path>            post a comment
  transition <KEY> <transition-name>          move workflow state
  label <KEY> --add <n> [--remove <n>]        toggle labels
  assign <KEY> <username>                     set assignee (Data Center `name`)
  field <KEY> <field-name> --value <v>        edit a field (string value)
  field <KEY> <field-name> --value-json <j>   edit a field (structured JSON value)
  attach <KEY> <file>                         attach a file

Configuration is environment only; the calling skill resolves it from
`<project-config>/issue-tracker-config.md` and exports it:
  ISSUE_TRACKER_URL      e.g. https://issues.apache.org/jira
  JIRA_API_TOKEN         required for writes (or the token file)
  JIRA_API_HOST          the host the token is confirmed for (or `host=` in the token file)
  JIRA_AUTH_SCHEME       Basic (default) or Bearer
  JIRA_USER              with Basic and a raw token, encodes `user:token`

Every request goes through `jira_bridge.rest.JiraRest`, so the bridge inherits its
rules: https only (http for loopback), the token sent only to its confirmed host,
redirects refused, and writes refused when the token was withheld.

Output: JSON on stdout.  Exit 2 on a usage or configuration error, 3 on an HTTP,
network or redirect failure.  The bridge executes mutations but never decides
whether to mutate: the calling skill gates every write on user confirmation.
"""

import json
import os
import re
import sys
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from jira_bridge.rest import JiraRest, JiraRestConfigError, JiraRestError
from jira_bridge.tracker_client import JiraClient, RefusedError, TrackerError

EXIT_USAGE = 2
EXIT_HTTP = 3
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-\d+$")
SEARCH_FIELDS = "summary,status,resolution,components,fixVersions,priority"


class BridgeError(Exception):
    def __init__(self, message: str, code: int = EXIT_USAGE) -> None:
        super().__init__(message)
        self.code = code


class Bridge:
    def __init__(self, url: str) -> None:
        self.url = url
        self.rest = JiraRest(url)

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
        payload: Any = None,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers = {"Content-Type": "application/json", **(headers or {})}
        try:
            status, data = self.rest.send(
                method, path, params=params, body=body, headers=headers
            )
        except JiraRestError as exc:
            # A write refused for want of a confirmed token is configuration, not HTTP.
            refused = "writes need a Jira token" in str(exc)
            raise BridgeError(str(exc), EXIT_USAGE if refused else EXIT_HTTP) from exc
        if not 200 <= status < 300:
            detail = data.decode("utf-8", "replace").strip()
            raise BridgeError(
                f"HTTP {status} {method} {self.url}{path}"
                + (f"\n{detail}" if detail else ""),
                EXIT_HTTP,
            )
        if status == 204 or not data.strip():
            return {}
        try:
            return json.loads(data)
        except ValueError as exc:
            raise BridgeError(
                f"non-JSON response from {method} {path}", EXIT_HTTP
            ) from exc

    def shape_issue(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        f = raw.get("fields") or {}

        def name(value: Any, attr: str = "name") -> Any:
            return value.get(attr) if isinstance(value, dict) else None

        return {
            "key": raw.get("key"),
            "title": f.get("summary"),
            "status": name(f.get("status")),
            "resolution": name(f.get("resolution")),
            "components": [c.get("name") for c in f.get("components") or []],
            "fixVersions": [v.get("name") for v in f.get("fixVersions") or []],
            "priority": name(f.get("priority")),
            "reporter": name(f.get("reporter"), "displayName"),
            "assignee": name(f.get("assignee"), "displayName"),
            "created": f.get("created"),
            "updated": f.get("updated"),
            "description": f.get("description"),
            "comments": [
                {
                    "author": name(c.get("author"), "displayName"),
                    "body": c.get("body"),
                    "created": c.get("created"),
                }
                for c in (f.get("comment") or {}).get("comments") or []
            ],
            "url": f"{self.url}/browse/{raw.get('key')}",
        }


def _key(args: Sequence[str]) -> str:
    key = args[0] if args else ""
    if not key:
        raise BridgeError("issue key is required (e.g. FOO-9999)")
    if not KEY_RE.match(key):
        raise BridgeError(f"'{key}' is not a valid tracker key")
    return key


def _flags(args: Sequence[str], *names: str) -> dict[str, list[str]]:
    """Values of `--name value` pairs; anything else is skipped, as the Groovy bridge did."""
    found: dict[str, list[str]] = {n: [] for n in names}
    i = 0
    while i < len(args):
        if args[i] in found and i + 1 < len(args):
            found[args[i]].append(args[i + 1])
            i += 2
        else:
            i += 1
    return found


def _existing_file(path: str, what: str) -> Path:
    file = Path(path)
    if not file.is_file():
        raise BridgeError(f"{what} not found: {path}")
    return file


def cmd_search(b: Bridge, args: Sequence[str]) -> Any:
    if not args or args[0].startswith("--"):
        raise BridgeError("search requires a JQL string")
    limits = _flags(args[1:], "--limit")["--limit"]
    try:
        limit = int(limits[-1]) if limits else 50
    except ValueError as exc:
        raise BridgeError(f"--limit must be an integer, got {limits[-1]!r}") from exc
    data = b.request(
        "GET",
        "/rest/api/2/search",
        params={"jql": args[0], "maxResults": limit, "fields": SEARCH_FIELDS},
    )
    issues = data.get("issues") or []
    return {
        "total": data.get("total"),
        "returned": len(issues),
        "issues": [b.shape_issue(i) for i in issues],
    }


def cmd_issue(b: Bridge, args: Sequence[str]) -> Any:
    key = _key(args)
    return b.shape_issue(
        b.request("GET", f"/rest/api/2/issue/{key}", params={"fields": "*all"})
    )


def cmd_projects(b: Bridge, args: Sequence[str]) -> Any:
    data = b.request("GET", "/rest/api/2/project") or []
    return {
        "count": len(data),
        "projects": [
            {"key": p.get("key"), "name": p.get("name"), "id": p.get("id")}
            for p in data
        ],
    }


def cmd_comment(b: Bridge, args: Sequence[str]) -> Any:
    key = _key(args)
    files = _flags(args[1:], "--body-file")["--body-file"]
    if not files:
        raise BridgeError("comment requires --body-file <path>")
    body = _existing_file(files[-1], "body file").read_text(encoding="utf-8")
    result = b.request(
        "POST", f"/rest/api/2/issue/{key}/comment", payload={"body": body}
    )
    return {"ok": True, "key": key, "commentId": result.get("id")}


def cmd_transition(b: Bridge, args: Sequence[str]) -> Any:
    key = _key(args)
    if len(args) < 2:
        raise BridgeError("transition requires a transition name")
    wanted = args[1]
    path = f"/rest/api/2/issue/{key}/transitions"
    available = b.request("GET", path).get("transitions") or []
    match = next(
        (t for t in available if str(t.get("name", "")).lower() == wanted.lower()),
        None,
    )
    if match is None:
        names = [t.get("name") for t in available]
        raise BridgeError(
            f"transition '{wanted}' not found for {key}; available: {names}", EXIT_HTTP
        )
    b.request("POST", path, payload={"transition": {"id": match["id"]}})
    return {
        "ok": True,
        "key": key,
        "transition": match["name"],
        "transitionId": match["id"],
    }


def cmd_label(b: Bridge, args: Sequence[str]) -> Any:
    key = _key(args)
    flags = _flags(args[1:], "--add", "--remove")
    added, removed = flags["--add"], flags["--remove"]
    if not added and not removed:
        raise BridgeError("label requires at least one --add or --remove flag")
    ops = [{"add": n} for n in added] + [{"remove": n} for n in removed]
    b.request("PUT", f"/rest/api/2/issue/{key}", payload={"update": {"labels": ops}})
    return {"ok": True, "key": key, "added": added, "removed": removed}


def cmd_assign(b: Bridge, args: Sequence[str]) -> Any:
    key = _key(args)
    if len(args) < 2:
        raise BridgeError("assign requires a username")
    # Data Center payload; Cloud uses accountId.
    b.request("PUT", f"/rest/api/2/issue/{key}/assignee", payload={"name": args[1]})
    return {"ok": True, "key": key, "assignee": args[1]}


def cmd_field(b: Bridge, args: Sequence[str]) -> Any:
    key = _key(args)
    if len(args) < 2 or args[1].startswith("--"):
        raise BridgeError("field requires a field name")
    name = args[1]
    flags = _flags(args[2:], "--value", "--value-json")
    if flags["--value-json"]:
        try:
            value = json.loads(flags["--value-json"][-1])
        except ValueError as exc:
            raise BridgeError(f"--value-json is not valid JSON: {exc}") from exc
    elif flags["--value"]:
        value = flags["--value"][-1]
    else:
        raise BridgeError("field requires --value <string> or --value-json <json>")
    b.request("PUT", f"/rest/api/2/issue/{key}", payload={"fields": {name: value}})
    return {"ok": True, "key": key, "field": name, "value": value}


def cmd_attach(b: Bridge, args: Sequence[str]) -> Any:
    key = _key(args)
    if len(args) < 2:
        raise BridgeError("attach requires a file path")
    file = _existing_file(args[1], "file")
    # JiraClient owns the multipart encoding; it sends through the same JiraRest.
    client = JiraClient(base_url=b.url, project="", rest=b.rest)
    try:
        result = client.attach(key, file.name, file.read_bytes())
    except TrackerError as exc:
        code = EXIT_USAGE if isinstance(exc, RefusedError) else EXIT_HTTP
        raise BridgeError(str(exc), code) from exc
    items = result if isinstance(result, list) else [result or {}]
    return {
        "ok": True,
        "key": key,
        "attachments": [
            {"id": a.get("id"), "filename": a.get("filename")} for a in items
        ],
    }


COMMANDS: dict[str, Callable[[Bridge, Sequence[str]], Any]] = {
    "search": cmd_search,
    "issue": cmd_issue,
    "projects": cmd_projects,
    "comment": cmd_comment,
    "transition": cmd_transition,
    "label": cmd_label,
    "assign": cmd_assign,
    "field": cmd_field,
    "attach": cmd_attach,
}


def _tracker_url(env: Mapping[str, str]) -> str:
    url = env.get("ISSUE_TRACKER_URL", "").strip().rstrip("/")
    if not url:
        raise BridgeError(
            "ISSUE_TRACKER_URL not set in the environment (the calling skill resolves it "
            "from <project-config>/issue-tracker-config.md and exports it)"
        )
    # JiraRest checks the scheme and host; credentials in the URL are refused here.
    if urllib.parse.urlsplit(url).username is not None:
        raise BridgeError(
            "ISSUE_TRACKER_URL must not carry credentials; use JIRA_API_TOKEN"
        )
    return url


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] in (["-h"], ["--help"]):
        print(f"usage: jira-bridge <subcommand> [args] ({', '.join(COMMANDS)})")
        return 0
    try:
        if not args:
            raise BridgeError(
                f"usage: jira-bridge <subcommand> [args] ({', '.join(COMMANDS)})"
            )
        command = COMMANDS.get(args[0])
        if command is None:
            raise BridgeError(
                f"unknown subcommand '{args[0]}' (expected: {', '.join(COMMANDS)})"
            )
        url = _tracker_url(os.environ)
        try:
            bridge = Bridge(url)
        except JiraRestConfigError as exc:
            raise BridgeError(f"ISSUE_TRACKER_URL: {exc}") from exc
        if bridge.rest.auth_note:
            print(f"jira-bridge: note: {bridge.rest.auth_note}", file=sys.stderr)
        result = command(bridge, args[1:])
    except BridgeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code
    print(json.dumps(result, indent=4, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
