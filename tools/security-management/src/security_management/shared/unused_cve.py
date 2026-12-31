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
"""A reserved CVE ID that no issue needs any more: keep it for the next one, or retract it.

`cve_authority.unused_ids` decides: `reuse` (the default) or `retract`. An ID
is kept only while its record is still `allocated` and nobody outside the team
was given it. An ID a reporter or a public text already names would point two
readers at two different bugs, so that one is retracted; when nobody knows
whether it was shared, the answer is `ask`, never `keep`.

Kept IDs live as comments on the tracker's one open ledger issue (the
`rejections-ledger` label), next to the rejection records and under their own
marker, so the statistics that count rejections do not see them. Comments are
only ever added: a `kept` record offers the ID, a `used` record takes it off.
The first `used` record after a `kept` one wins. A tracker claims an ID by
posting `used` *before* it writes the ID anywhere, then reads the ledger back
(`check_claim`), so two runs can never both go on with one ID. For the same
reason a tracker gives up its own claim (field and label) before the `kept`
record is posted.
"""

import json
import posixpath
import re
from collections.abc import Mapping, Sequence
from typing import Any

from security_management.shared import cve_tool, refs
from security_management.shared.rollup import one_line
from security_management.shared.selectors import CVE
from security_management.shell import dq, w

REUSE, RETRACT = "reuse", "retract"
SETTINGS = (REUSE, RETRACT)
ALLOCATED = "allocated"
LEDGER_LABEL = "rejections-ledger"
#: One token without a space, so `issue-comments-contain` can search for it as a literal id.
MARKER_ID = "unused-cve-v1"
MARKER = f"<!-- {MARKER_ID} -->"
CVE_FIELD = "CVE tool link"
CVE_LABEL = "cve allocated"
EMPTY_FIELD = "_No response_"
VETTED = "~/.claude/magpie/vetted-ops/launcher/vetted-op"
_KEYS = ("cve", "status", "tracker", "date")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_NUMBER = re.compile(r"#?(\d+)")
_BACKEND_ID = re.compile(r"[A-Za-z][A-Za-z0-9._-]*-[0-9]+")
# What `refs.tracker_link` writes: `[owner/repo#12](url)`, `[SEC-0012](url)` or a bare backend ID.
_RECORD_TRACKER = re.compile(
    r"\[(?:[\w.-]+/[\w.-]+#)?(?P<linked>[A-Za-z0-9][A-Za-z0-9._-]*)\]\(\S+\)|(?P<bare>[A-Za-z][A-Za-z0-9._-]*-[0-9]+)"
)


def setting(data: Mapping[str, Any]) -> str:
    value = one_line(data.get("unused_ids")).lower() or REUSE
    if value not in SETTINGS:
        raise ValueError(f"cve_authority.unused_ids {value!r} is not one of {', '.join(SETTINGS)}")
    return value


def _cve(value: object) -> str:
    cve_id = one_line(value).upper()
    if not CVE.match(cve_id):
        raise ValueError(f"{cve_id!r} is not a CVE ID of the form CVE-YYYY-NNNNN")
    return cve_id


def _tracker_id(value: object) -> str:
    """A tracker as the ledger compares it: `12` for 12, `"12"` and `"#12"`, or a backend ID."""
    text = "" if isinstance(value, bool) else one_line(value)
    number = _NUMBER.fullmatch(text)
    if number and int(number.group(1)) > 0:
        return str(int(number.group(1)))
    if _BACKEND_ID.fullmatch(text):
        return text
    raise ValueError(f"{value!r} is not a tracker number or ID")


def _date(data: Mapping[str, Any]) -> str:
    date = one_line(data.get("date"))
    if not _DATE.fullmatch(date):
        raise ValueError("date is required, as YYYY-MM-DD")
    return date


def _workspace(data: Mapping[str, Any]) -> str:
    workspace = str(data.get("workspace") or "").strip()
    if not workspace.startswith("/"):
        raise ValueError("workspace is empty or relative: pass the policy's vetted-ops workspace")
    return posixpath.normpath(workspace)


def _caller(data: Mapping[str, Any]) -> str:
    caller = one_line(data.get("caller"))
    if not re.fullmatch(r"security-[a-z-]+", caller):
        raise ValueError(f"caller {caller!r} is not a security skill's vetted-ops caller")
    return caller


def _github(data: Mapping[str, Any]) -> bool:
    return str(data.get("platform") or "github") == "github"


def reads(data: Mapping[str, Any]) -> dict[str, str]:
    """The ledger lookup, and the read of the kept-ID records once its number is known."""
    base = f"{VETTED} vetted-op-read --caller {_caller(data)}"
    label = one_line(data.get("ledger_label")) or LEDGER_LABEL
    out = {"find_ledger": f"{base} issue-list-label open {w(label)}"}
    if data.get("ledger"):
        ledger = w(_tracker_id(data["ledger"]))
        out["read_ledger"] = (
            f"{base} issue-comments-contain {ledger} {MARKER_ID}"
            if _github(data)
            else f"{base} issue-comments {ledger}"
        )
    return out


def state_command(data: Mapping[str, Any], cve_id: str) -> str:
    pmc = one_line(data.get("pmc"))
    return cve_tool.command(
        data, "fetch", "--cve-id", cve_id, "--state-only", *(("--pmc", pmc) if pmc else ())
    )


def decide(data: Mapping[str, Any]) -> dict[str, Any]:
    """What happens to an ID no issue needs: `keep`, `retract`, `ask` or `probe`.

    `state` is the generic state the CVE tool printed; `shared` is true when a
    reporter mail or any public text names the ID, false when that was checked
    and none does, and left out when nobody knows.
    """
    cve_id = _cve(data.get("cve_id"))

    def out(action: str, reason: str, **extra: Any) -> dict[str, Any]:
        return {"ok": True, "cve_id": cve_id, "action": action, "reason": reason, **extra}

    if setting(data) == RETRACT:
        return out("retract", "`cve_authority.unused_ids` is `retract`")
    state = one_line(data.get("state")).lower()
    if not state:
        return out("probe", "read the record's state first", command=state_command(data, cve_id))
    if state == "unknown":
        return out("ask", f"the state of {cve_id} is unknown: ask the user whether to keep or retract it")
    if state != ALLOCATED:
        return out("retract", f"the record is `{state}`, and only an `{ALLOCATED}` one can be reused")
    shared = data.get("shared")
    if shared is not None and not isinstance(shared, bool):
        raise ValueError("shared is true, false, or left out when it is unknown")
    if shared:
        return out("retract", f"{cve_id} was already given to someone outside the team")
    if shared is None:
        return out(
            "ask",
            f"ask the user whether {cve_id} was ever given to anyone outside the team "
            "(a mail to the reporter, a public text): keep it only when it was not",
        )
    if not data.get("ledger"):
        label = one_line(data.get("ledger_label")) or LEDGER_LABEL
        return out(
            "ask",
            f"no open `{label}` issue to record {cve_id} on: ask the user to create one, or to retract the ID",
        )
    return out("keep", f"{cve_id} is still `{ALLOCATED}` and was never given out: keep it for the next issue")


def record(data: Mapping[str, Any], cve_id: str, status: str, tracker_id: str) -> str:
    link = refs.tracker_link(
        str(data["tracker"]), tracker_id, data.get("issue_url"), str(data.get("platform") or "github")
    )
    values = {"cve": cve_id, "status": status, "tracker": link, "date": _date(data)}
    return "\n".join([MARKER, *(f"{key}: {values[key]}" for key in _KEYS)]) + "\n"


def keep_plan(data: Mapping[str, Any]) -> dict[str, Any]:
    """The writes that free an ID: the tracker's claim goes first, the `kept` record last.

    With `joined_cve` the tracker shares another tracker's CVE from now on: its
    field is pointed there and its `cve allocated` label stays.
    """
    decision = decide(data)
    if decision["action"] != "keep":
        return {"ok": False, "refused": f"not kept: {decision['reason']}"}
    cve_id = decision["cve_id"]
    number, ledger = _tracker_id(data.get("number")), _tracker_id(data["ledger"])
    if number == ledger:
        raise ValueError(f"{number} is the ledger issue, not the tracker that gives the ID up")
    workspace, caller = _workspace(data), _caller(data)
    field = one_line(data.get("cve_field")) or CVE_FIELD
    label = one_line(data.get("cve_allocated_label")) or CVE_LABEL
    labels = data.get("labels")
    joined = _cve(data["joined_cve"]) if data.get("joined_cve") else None
    if joined == cve_id:
        raise ValueError(f"the tracker still uses {cve_id}: there is nothing to keep")
    value = EMPTY_FIELD
    if joined:
        value = cve_tool.record_url(one_line(data.get("record_url_template")), joined)
    field_file = f"{workspace}/unused-cve-{number}-field.md"
    record_file = f"{workspace}/unused-cve-{number}-kept.md"
    ops: list[dict[str, Any]] = [{"op": "body-field-set", "params": [number, field, field_file]}]
    if not joined and (labels is None or label in _names(labels)):
        ops.append({"op": "issue-remove-label", "params": [number, label]})
    ops.append({"op": "issue-comment", "params": [ledger, record_file]})
    return {
        "ok": True,
        "cve_id": cve_id,
        "files": [
            {"path": field_file, "text": value + "\n"},
            {"path": record_file, "text": record(data, cve_id, "kept", number)},
        ],
        "ops": ops,
        "commands": [_command(caller, op) for op in ops],
        "on_failure": "stop: never post the `kept` record while the tracker still names the ID",
    }


def _names(value: Any) -> list[str]:
    if isinstance(value, Mapping):
        value = value.get("nodes") or []
    return [str(v.get("name") if isinstance(v, Mapping) else v) for v in value or []]


def _command(caller: str, op: Mapping[str, Any]) -> str:
    entry = "vetted-op-tracker" if op["op"] == "body-field-set" else "vetted-op"
    number, *rest = op["params"]
    args = [w(str(number)), *(w(p) if p.startswith("/") else dq(p) for p in rest)]
    return " ".join((VETTED, entry, "--caller", caller, op["op"], *args))


def _comments(value: Any) -> list[Mapping[str, Any]]:
    """Comments as a list, as the JSON lines `issue-comments-contain` prints, or as one object holding them."""
    if isinstance(value, str):
        value = [json.loads(line) for line in value.splitlines() if line.strip()]
    if isinstance(value, Mapping):
        value = value.get("comments")
    if value is None:
        raise ValueError("comments is missing: pass what the ledger read printed, even when it is empty")
    if not isinstance(value, Sequence) or not all(isinstance(c, Mapping) for c in value):
        raise ValueError("comments must be the ledger's comments, or the JSON lines the read printed")
    found = list(value)
    if found and all(isinstance(c.get("id"), int) for c in found):
        found.sort(key=lambda c: c["id"])
    return found


def _parse(text: str) -> dict[str, str] | None:
    """One record, only when the marker opens the comment: a quoted or embedded marker is not one."""
    lines = text.replace("\r\n", "\n").strip().split("\n")
    if lines[0].strip() != MARKER:
        return None
    values: dict[str, str] = {}
    for line in lines[1:]:
        key, sep, value = line.partition(":")
        if sep and key.strip() in _KEYS and key.strip() not in values:
            values[key.strip()] = value.strip()
    owner = _RECORD_TRACKER.fullmatch(values.get("tracker", ""))
    if not CVE.match(values.get("cve", "")) or values.get("status") not in ("kept", "used") or not owner:
        return None
    return {
        "cve": values["cve"],
        "status": values["status"],
        "tracker": owner.group("linked") or owner.group("bare"),
    }


def ledger_state(comments: Any) -> dict[str, Any]:
    """`free`: ID -> the tracker that gave it up, oldest first; `used`: ID -> the tracker that holds it."""
    free: dict[str, str] = {}
    used: dict[str, str] = {}
    ignored: list[str] = []
    for comment in _comments(comments):
        body = str(comment.get("body") or "")
        entry = _parse(body)
        if entry is None:
            if MARKER_ID in body:
                ignored.append(f"an unreadable record ({one_line(comment.get('url')) or 'no URL'})")
            continue
        cve_id, tracker = entry["cve"], entry["tracker"]
        if entry["status"] == "used":
            if cve_id in free:
                del free[cve_id]
                used[cve_id] = tracker
            elif used.get(cve_id) != tracker:
                ignored.append(f"{cve_id} claimed by {tracker}, but it was not free")
        elif cve_id in used and used[cve_id] != tracker:
            # Only the tracker holding the ID can give it up again: a late or repeated post must not free it.
            ignored.append(f"{cve_id} given up by {tracker}, but {used[cve_id]} holds it")
        else:
            used.pop(cve_id, None)
            free.setdefault(cve_id, tracker)
    return {"free": free, "used": used, "ignored": ignored}


def pick(data: Mapping[str, Any]) -> dict[str, Any]:
    """Which kept ID each issue gets: `find-ledger`, `read-ledger`, `probe`, `reuse` or `reserve`.

    `states` maps each kept ID to the state the CVE tool printed. An ID whose
    record is no longer `allocated` is passed over and named in `skipped`.
    `resume` lists the issues an earlier run already claimed an ID for.
    """
    issues = [_tracker_id(n) for n in data.get("issues") or []]
    if not issues or len(set(issues)) != len(issues):
        raise ValueError("issues must list each tracker that needs a CVE ID once")

    def out(verdict: str, reason: str, **extra: Any) -> dict[str, Any]:
        return {"ok": True, "verdict": verdict, "reason": reason, **extra}

    if setting(data) == RETRACT:
        return out("reserve", "`cve_authority.unused_ids` is `retract`: no ID is kept", reserve=issues)
    if "ledger" not in data:
        return out("find-ledger", "look the ledger issue up", command=reads(data)["find_ledger"])
    if not data["ledger"]:
        return out("reserve", "no open ledger issue, so no ID was kept", reserve=issues)
    if "comments" not in data:
        return out("read-ledger", "read the kept-ID records", command=reads(data)["read_ledger"])
    state = ledger_state(data["comments"])
    resume = {n: cve_id for cve_id, n in state["used"].items() if n in issues}
    waiting = [n for n in issues if n not in resume]
    states = {str(k).upper(): one_line(v).lower() for k, v in (data.get("states") or {}).items()}
    usable: list[str] = []
    skipped: list[dict[str, str]] = []
    probe: list[str] = []
    for cve_id in state["free"]:
        if len(usable) + len(probe) == len(waiting):
            break
        if cve_id not in states:
            probe.append(cve_id)
        elif states[cve_id] == ALLOCATED:
            usable.append(cve_id)
        else:
            skipped.append({"cve_id": cve_id, "state": states[cve_id] or "unknown"})
    notes = {"skipped": skipped, "ignored": state["ignored"], "resume": resume}
    if probe:
        return out(
            "probe",
            "read each kept ID's state, then run this again with `states`",
            commands={cve_id: state_command(data, cve_id) for cve_id in probe},
            **notes,
        )
    assigned = dict(zip(waiting, usable, strict=False))
    reserve = [n for n in waiting if n not in assigned]
    if not assigned and not resume:
        return out("reserve", "no kept ID can be reused", reserve=reserve, **notes)
    return out(
        "reuse",
        "propose the kept ID; reserve a new one instead when the user says so",
        assigned=assigned,
        given_up_by={cve_id: state["free"][cve_id] for cve_id in assigned.values()},
        reserve=reserve,
        **notes,
    )


def claim(data: Mapping[str, Any]) -> dict[str, Any]:
    """The `used` record that takes a kept ID off the ledger, posted before the ID is written anywhere."""
    cve_id, number = _cve(data.get("cve_id")), _tracker_id(data.get("issue"))
    if setting(data) == RETRACT:
        return {"ok": False, "refused": "`cve_authority.unused_ids` is `retract`: no kept ID is reused"}
    ledger = _tracker_id(data.get("ledger"))
    if one_line(data.get("state")).lower() != ALLOCATED:
        return {"ok": False, "refused": f"the record of {cve_id} is not `{ALLOCATED}`: it cannot be reused"}
    if cve_id not in ledger_state(data.get("comments"))["free"]:
        return {"ok": False, "refused": f"{cve_id} is not free on the ledger: run pick again"}
    path = f"{_workspace(data)}/unused-cve-{number}-used.md"
    op = {"op": "issue-comment", "params": [ledger, path]}
    return {
        "ok": True,
        "cve_id": cve_id,
        "files": [{"path": path, "text": record(data, cve_id, "used", number)}],
        "ops": [op],
        "commands": [_command(_caller(data), op)],
        "then": reads(data)["read_ledger"],
    }


def check_claim(data: Mapping[str, Any]) -> dict[str, Any]:
    """After the `used` record landed: whether this tracker holds the ID. Only then is it written to the tracker."""
    cve_id, number = _cve(data.get("cve_id")), _tracker_id(data.get("issue"))
    state = ledger_state(data.get("comments"))
    holder = state["used"].get(cve_id)
    if holder == number:
        return {"ok": True, "won": True, "cve_id": cve_id, "message": f"{cve_id} belongs to {number} now"}
    if holder:
        message = f"{holder} claimed {cve_id} first: run pick again, and never write {cve_id} to {number}"
    else:
        message = f"the ledger does not show the claim on {cve_id} yet: read it again, and write nothing before it does"
    return {"ok": True, "won": False, "cve_id": cve_id, "holder": holder, "message": message}
