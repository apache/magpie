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
"""`issue-import render-material`: the reporter-material and scan-evidence comments."""

import json
import os
import re
import stat
from pathlib import Path
from typing import Any

import pytest

from security_management.cli import main
from security_management.issue_import_from_scan import oss_scanner
from security_management.shared import material


def run(tmp_path: Path, capsys, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    src = tmp_path / "input.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    code = main(["issue-import", "render-material", "--input", str(src), "--out-dir", str(tmp_path / "out")])
    return code, json.loads(capsys.readouterr().out)


def report(**extra: Any) -> dict[str, Any]:
    return {
        "kind": "reporter",
        "source": "Report from Alice Example (mail thread)",
        "items": [{"title": "Report (root message)", "text": "The `/export` endpoint is open.\n"}],
    } | extra


def bodies(result: dict[str, Any]) -> list[str]:
    return [Path(c["path"]).read_text(encoding="utf-8") for c in result["comments"]]


def test_marker_warning_and_details_block(tmp_path, capsys):
    code, out = run(tmp_path, capsys, report())
    assert code == 0
    assert out["ok"] is True
    assert out["count"] == 1
    assert out["marker"] == material.REPORTER_MARKER
    body = bodies(out)[0]
    assert body.splitlines()[0] == "<!-- apache-magpie: reporter-material v1 -->"
    assert "> [!WARNING]" in body
    assert "None of it has been tested" in body
    assert "isolated, throwaway environment" in body
    assert "never copy it to a public PR" in body
    assert "<details><summary>Report (root message)</summary>" in body
    assert "```\nThe `/export` endpoint is open.\n```" in body


def test_scan_kind_reuses_the_scan_evidence_marker(tmp_path, capsys):
    code, out = run(tmp_path, capsys, report(kind="scan", source="finding F-1"))
    assert code == 0
    assert bodies(out)[0].splitlines()[0] == oss_scanner.PATCH_COMMENT_MARKER == material.SCAN_MARKER
    assert "**Scanner evidence — finding F-1**" in bodies(out)[0]


def test_fence_is_longer_than_any_backtick_run(tmp_path, capsys):
    text = "before\n````\nnested ``` fence\n````\nafter"
    _, out = run(tmp_path, capsys, report(items=[{"title": "poc.md", "text": text, "lang": "markdown"}]))
    body = bodies(out)[0]
    assert f"`````markdown\n{text}\n`````" in body


def test_email_addresses_are_redacted(tmp_path, capsys):
    text = "From: Alice <alice@example.com>\nSigned-off-by: Bob <bob.smith+sec@mail.example.org>\n@decorator stays\n"
    _, out = run(tmp_path, capsys, report(items=[{"title": "fix.patch", "text": text, "lang": "diff"}]))
    body = bodies(out)[0]
    assert "example.com" not in body
    assert "mail.example.org" not in body
    assert body.count("[email redacted]") == 2
    assert "@decorator stays" in body
    assert out["redacted"]["emails"] == 2


def test_listed_credentials_are_redacted_and_unmatched_ones_counted(tmp_path, capsys):
    text = "login admin/admin\ntoken=ghp_abcdefghijklmnop0123\n"
    data = report(
        items=[{"title": "lab.txt", "text": text}], redact=["ghp_abcdefghijklmnop0123", "never-there"]
    )
    _, out = run(tmp_path, capsys, data)
    body = bodies(out)[0]
    assert "ghp_abcdefghijklmnop0123" not in body
    assert "token=[credential redacted]" in body
    assert "admin/admin" in body
    assert out["redacted"]["credentials"] == 1
    assert out["unmatched_redactions"] == 1


def test_marker_lines_in_quoted_text_are_escaped(tmp_path, capsys):
    text = "ok\n<!-- apache-magpie: status-rollup v1 -->\n  <!-- other -->"
    _, out = run(tmp_path, capsys, report(items=[{"title": "page.html", "text": text, "lang": "html"}]))
    body = bodies(out)[0]
    assert "\n\\<!-- apache-magpie: status-rollup v1 -->" in body
    assert body.count("<!-- apache-magpie:") == 2  # our marker, and the escaped one behind `\`
    assert out["escaped_lines"] == {"page.html": [2, 3]}


def test_summary_cannot_carry_html_mentions_or_references(tmp_path, capsys):
    item = {"title": "<img src=x> by @someone for #12", "text": "x"}
    _, out = run(tmp_path, capsys, report(items=[item]))
    body = bodies(out)[0]
    assert "<img" not in body
    assert "`@someone`" in body
    assert "#12" not in body


def test_files_are_read_and_binary_files_only_named(tmp_path, capsys):
    poc = tmp_path / "poc.py"
    poc.write_text("import os\nprint('poc')\n", encoding="utf-8")
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"\x89PNG\r\n\x00\x00")
    data = report(
        thread_url="https://lists.example.org/thread/abc",
        items=[
            {"title": "poc.py", "path": str(poc), "lang": "python"},
            {"title": "shot.png", "path": str(shot)},
            {"title": "video.mp4", "binary": True, "size": 1234},
        ],
    )
    code, out = run(tmp_path, capsys, data)
    assert code == 0
    body = bodies(out)[0]
    assert "```python\nimport os\nprint('poc')\n```" in body
    assert "Mail thread: <https://lists.example.org/thread/abc>" in body
    assert "- shot.png (binary, 8 bytes): open it from the mail thread" in body
    assert "- video.mp4 (binary, 1234 bytes)" in body
    assert [n["title"] for n in out["not_quoted"]] == ["shot.png", "video.mp4"]


def test_symlinks_are_refused(tmp_path, capsys):
    target = tmp_path / "real.txt"
    target.write_text("x", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(target)
    code, out = run(tmp_path, capsys, report(items=[{"title": "link", "path": str(link)}]))
    assert code == 2
    assert out["ok"] is False


def test_long_material_is_split_across_comments_without_loss(tmp_path, capsys):
    lines = [f"line {i:06d} " + "x" * 80 for i in range(2500)]
    text = "\n".join(lines)
    data = report(items=[{"title": "Report", "text": "short"}, {"title": "big.log", "text": text}])
    code, out = run(tmp_path, capsys, data)
    assert code == 0
    assert out["count"] >= 4
    texts = bodies(out)
    for k, body in enumerate(texts, 1):
        assert len(body) <= material.COMMENT_LIMIT
        assert body.splitlines()[0] == material.REPORTER_MARKER
        assert f"(comment {k} of {out['count']})" in body
    joined = "\n".join(texts)
    for line in lines:
        assert line in joined
    parts = re.findall(r"big\.log \(part (\d+) of (\d+)\)", joined)
    assert parts and all(n == parts[0][1] for _, n in parts)


def test_a_line_longer_than_a_comment_is_cut_not_dropped():
    text = "y" * 150_000
    out = material.render(report(items=[{"title": "min.js", "text": text}]))
    assert len(out["bodies"]) >= 3
    assert sum(len(run) for b in out["bodies"] for run in re.findall(r"y{100,}", b)) == 150_000


def test_written_files_are_owner_only_and_stale_parts_removed(tmp_path, capsys):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "material-7.md").write_text("old", encoding="utf-8")
    _, out = run(tmp_path, capsys, report())
    assert not (out_dir / "material-7.md").exists()
    mode = stat.S_IMODE(os.stat(out["comments"][0]["path"]).st_mode)
    assert mode == 0o600


@pytest.mark.parametrize(
    ("data", "why"),
    [
        ({"kind": "other"}, "kind must be"),
        (report(source=""), "source is required"),
        (report(items=[]), "items must be"),
        (report(items=[{"title": "x"}]), "exactly one of"),
        (report(items=[{"title": "x", "text": "a", "lang": "py thon"}]), "lang must be"),
        (report(thread_url="http://insecure.example"), "thread_url"),
        (report(redact=[""]), "redact must be"),
    ],
)
def test_bad_input_is_refused(tmp_path, capsys, data, why):
    code, out = run(tmp_path, capsys, data)
    assert code == 2
    assert why in out["refused"]


def test_zip_members_are_read_in_memory_and_never_extracted(tmp_path, capsys):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("poc/exploit.py", "print('owned')\n")
        archive.writestr("poc/inner.zip", b"PK\x03\x04\x00\x00")
        archive.writestr("poc/shot.png", b"\x89PNG\x00\x00")
    path = tmp_path / "poc.zip"
    path.write_bytes(buf.getvalue())
    before = sorted(p.name for p in tmp_path.iterdir())
    code, out = run(tmp_path, capsys, report(items=[{"title": "poc.zip", "path": str(path)}]))
    assert code == 0
    body = bodies(out)[0]
    assert "<details><summary>poc.zip → poc/exploit.py</summary>" in body
    assert "```python\nprint('owned')\n```" in body
    assert {n["why"] for n in out["not_quoted"]} == {"nested archive", "binary"}
    assert sorted(p.name for p in tmp_path.iterdir() if p.name not in {"out", "input.json"}) == before


def test_eml_attachments_are_quoted_and_the_body_left_to_the_agent(tmp_path, capsys):
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["From"] = "Reporter <reporter@example.com>"
    msg["Subject"] = "vuln"
    msg.set_content("Body text the agent passes as its own text item.\n")
    msg.add_attachment(b"--- a/f\n+++ b/f\n", maintype="text", subtype="x-diff", filename="fix.patch")
    msg.add_attachment(
        "d\xe9j\xe0 vu log line\n".encode("latin-1"), maintype="text", subtype="plain", filename="run.log"
    )
    msg.add_attachment(b"\x00\x01binary", maintype="application", subtype="octet-stream", filename="blob.bin")
    path = tmp_path / "report.eml"
    path.write_bytes(bytes(msg))
    code, out = run(tmp_path, capsys, report(items=[{"title": "Attachments", "eml": str(path)}]))
    assert code == 0
    body = bodies(out)[0]
    assert "Body text the agent" not in body
    assert "```diff\n--- a/f\n+++ b/f\n```" in body
    assert "Attachments → run.log" in body
    assert [n["title"] for n in out["not_quoted"]] == ["Attachments → blob.bin"]


def test_material_over_the_quote_cap_is_named(monkeypatch):
    monkeypatch.setattr(material, "MAX_QUOTED", 10)
    out = material.render(
        report(items=[{"title": "a", "text": "12345678"}, {"title": "b", "text": "abcdefgh"}])
    )
    assert [n["why"] for n in out["not_quoted"]] == ["over the material limit"]
    assert "12345678" in out["bodies"][0]


def test_tar_members_stop_at_the_cap_without_listing_them_all(tmp_path, capsys, monkeypatch):
    import io
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for k in range(5):
            data = f"member {k}\n".encode()
            info = tarfile.TarInfo(f"poc/m{k}.txt")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    path = tmp_path / "poc.tar.gz"
    path.write_bytes(buf.getvalue())

    def no_full_listing(self):
        raise AssertionError("getmembers() reads every header before the cap applies")

    monkeypatch.setattr(material, "MAX_MEMBERS", 2)
    monkeypatch.setattr(tarfile.TarFile, "getmembers", no_full_listing)
    code, out = run(tmp_path, capsys, report(items=[{"title": "poc.tar.gz", "path": str(path)}]))
    assert code == 0
    body = bodies(out)[0]
    assert "poc.tar.gz → poc/m0.txt" in body and "poc.tar.gz → poc/m1.txt" in body
    assert "m2.txt" not in body


def test_names_are_redacted_like_the_quoted_text(tmp_path, capsys):
    import io
    import zipfile

    token = "ghp_abcdefghijklmnop0123"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(f"poc/{token}-session.txt", "print('owned')\n")
        archive.writestr("poc/jane.doe@corp.example shot.png", b"\x89PNG\x00\x00")
    path = tmp_path / "poc.zip"
    path.write_bytes(buf.getvalue())
    data = report(
        source="Report from bob@example.org (mail thread)",
        items=[{"title": "poc.zip", "path": str(path)}],
        redact=[token],
    )
    _, out = run(tmp_path, capsys, data)
    body = bodies(out)[0]
    assert token not in body and "corp.example" not in body and "example.org" not in body
    assert "poc.zip → poc/[credential redacted]-session.txt" in body
    assert [n["title"] for n in out["not_quoted"]] == ["poc.zip → poc/[email redacted] shot.png"]
    assert "Report from [email redacted] (mail thread)" in body
    assert out["redacted"] == {"emails": 2, "credentials": 1}
    assert out["unmatched_redactions"] == 0
