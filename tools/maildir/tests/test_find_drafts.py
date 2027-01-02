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

import json
import mailbox
from typing import Any, Literal

from maildir_draft.create_draft import build_message, write_draft
from maildir_draft.find_drafts import find_drafts, main


def _draft(drafts, **kwargs: Any):
    defaults: dict[str, Any] = {
        "sender": "me@example.org",
        "to": "you@example.org",
        "subject": "Hi",
        "body": "b\n",
    }
    write_draft(build_message(**{**defaults, **kwargs}), drafts)


def _maildir_message(drafts, *, subject: str, subdir: Literal["new", "cur"], flags: str | None = None):
    box = mailbox.Maildir(str(drafts), create=True)
    message = mailbox.MaildirMessage(
        build_message(
            sender="me@example.org",
            to="reporter@example.org",
            subject=subject,
            body="body\n",
            in_reply_to="<parent@example.org>",
        )
    )
    message.set_subdir(subdir)
    if flags is not None:
        message.set_flags(flags)
    key = box.add(message)
    box.flush()
    return key


def test_missing_maildir_yields_nothing_and_creates_nothing(tmp_path):
    drafts = tmp_path / "Drafts"
    assert find_drafts(drafts, subject="anything") == []
    assert not drafts.exists()


def test_matches_by_thread_message_id(tmp_path):
    drafts = tmp_path / "Drafts"
    _draft(
        drafts, subject="Re: report", in_reply_to="<parent@example.org>", references=["<root@example.org>"]
    )
    _draft(drafts, subject="Re: other", in_reply_to="<elsewhere@example.org>")

    by_parent = find_drafts(drafts, message_ids=["<parent@example.org>"])
    assert [d["subject"] for d in by_parent] == ["Re: report"]
    # The root of the chain matches too: References carries it.
    by_root = find_drafts(drafts, message_ids=["<root@example.org>"])
    assert [d["subject"] for d in by_root] == ["Re: report"]
    assert by_root[0]["draft_flag"] is True


def test_matches_raw_utf8_thread_headers(tmp_path):
    drafts = tmp_path / "Drafts"
    box = mailbox.Maildir(str(drafts), create=True)
    # Store wire bytes so the email parser sees the UTF-8 headers unchanged.
    key = box.add("In-Reply-To: <回复@example.org>\r\nReferences: <报告@example.org>\r\n\r\nHi".encode())
    box.close()

    for wanted in ("报告@example.org", "<回复@example.org>"):
        (match,) = find_drafts(drafts, message_ids=[wanted])
        assert match["file"] == key
        assert match["in_reply_to"] == "<回复@example.org>"
    assert find_drafts(drafts, message_ids=["其他@example.org"]) == []


def test_subject_ignores_reply_prefixes_and_case(tmp_path):
    drafts = tmp_path / "Drafts"
    _draft(drafts, subject="RE: Re: Path traversal in upload")
    assert len(find_drafts(drafts, subject="path traversal")) == 1
    assert len(find_drafts(drafts, subject="Fwd: path TRAVERSAL in upload")) == 1
    assert find_drafts(drafts, subject="unrelated") == []


def test_cli_matches_mime_encoded_subject(tmp_path, capsys):
    drafts = tmp_path / "Drafts"
    _draft(drafts, subject="Re: Café access")

    assert main(["--maildir", str(drafts), "--subject", "CAFÉ access"]) == 0
    assert [d["subject"] for d in json.loads(capsys.readouterr().out)] == ["Re: Café access"]


def test_matches_recipient_in_to_or_cc(tmp_path):
    drafts = tmp_path / "Drafts"
    _draft(drafts, to="reporter@example.com")
    _draft(drafts, to="someone@example.org", cc="Reporter@Example.com")
    _draft(drafts, to="nobody@example.org")
    assert len(find_drafts(drafts, to="reporter@example.com")) == 2


def test_no_criterion_lists_everything(tmp_path):
    drafts = tmp_path / "Drafts"
    _draft(drafts, subject="one")
    _draft(drafts, subject="two")
    assert sorted(d["subject"] for d in find_drafts(drafts)) == ["one", "two"]


def test_lists_unflagged_message_in_new_without_info_suffix(tmp_path):
    drafts = tmp_path / "Drafts"
    key = _maildir_message(drafts, subject="mutt postponed", subdir="new")

    assert [p.name for p in (drafts / "new").iterdir()] == [key]
    found = find_drafts(drafts)
    assert len(found) == 1
    assert found[0]["file"] == key
    assert found[0]["subject"] == "mutt postponed"
    assert found[0]["draft_flag"] is False


def test_lists_unflagged_message_in_cur_without_info_suffix(tmp_path):
    drafts = tmp_path / "Drafts"
    key = _maildir_message(drafts, subject="Thunderbird draft", subdir="cur")

    assert [p.name for p in (drafts / "cur").iterdir()] == [key]
    assert find_drafts(drafts)[0]["draft_flag"] is False


def test_lists_read_message_without_draft_flag(tmp_path):
    drafts = tmp_path / "Drafts"
    key = _maildir_message(drafts, subject="mutt postponed and read", subdir="cur", flags="S")

    assert [p.name for p in (drafts / "cur").iterdir()] == [f"{key}:2,S"]
    assert find_drafts(drafts)[0]["draft_flag"] is False


def test_lists_message_with_draft_flag(tmp_path):
    drafts = tmp_path / "Drafts"
    key = _maildir_message(drafts, subject="flagged draft", subdir="cur", flags="D")

    assert [p.name for p in (drafts / "cur").iterdir()] == [f"{key}:2,D"]
    assert find_drafts(drafts)[0]["draft_flag"] is True


def test_skips_trashed_message(tmp_path):
    drafts = tmp_path / "Drafts"
    key = _maildir_message(drafts, subject="trashed draft", subdir="cur", flags="DST")

    assert [p.name for p in (drafts / "cur").iterdir()] == [f"{key}:2,DST"]
    assert find_drafts(drafts) == []
    assert find_drafts(drafts, message_ids=["<parent@example.org>"]) == []


def test_read_only(tmp_path):
    drafts = tmp_path / "Drafts"
    _draft(drafts, subject="keep me")
    before = sorted(p.name for p in (drafts / "cur").iterdir())
    find_drafts(drafts, subject="keep")
    assert sorted(p.name for p in (drafts / "cur").iterdir()) == before


def test_cli_prints_json(tmp_path, capsys):
    drafts = tmp_path / "Drafts"
    _draft(drafts, subject="Re: report", in_reply_to="<parent@example.org>")
    assert main(["--maildir", str(drafts), "--message-id", "<parent@example.org>"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [d["subject"] for d in out] == ["Re: report"]
    assert out[0]["in_reply_to"] == "<parent@example.org>"


def test_message_ids_bare_or_bracketed_and_several_per_flag(tmp_path, capsys):
    drafts = tmp_path / "Drafts"
    _draft(drafts, subject="Re: a", in_reply_to="<a@example.org>")
    _draft(drafts, subject="Re: b", in_reply_to="<b@example.org>")
    assert [d["subject"] for d in find_drafts(drafts, message_ids=["a@example.org"])] == ["Re: a"]
    assert main(["--maildir", str(drafts), "--message-id", "a@example.org", "<b@example.org>"]) == 0
    assert sorted(d["subject"] for d in json.loads(capsys.readouterr().out)) == ["Re: a", "Re: b"]


def test_tilde_in_maildir_path_is_expanded(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    _draft("~/Mail/Drafts", subject="home draft")
    assert (tmp_path / "Mail" / "Drafts" / "cur").is_dir()
    assert [d["subject"] for d in find_drafts("~/Mail/Drafts")] == ["home draft"]


def test_subject_of_only_reply_prefixes_matches_nothing(tmp_path):
    drafts = tmp_path / "Drafts"
    _draft(drafts, subject="anything")
    assert find_drafts(drafts, subject="Re: ") == []


def test_main_reads_the_subject_from_a_file(tmp_path, capsys) -> None:
    drafts = tmp_path / "Drafts"
    write_draft(
        build_message(sender="me@example.org", to="you@example.org", subject="Re: $(name) report", body="x"),
        drafts,
    )
    subject = tmp_path / "subject.txt"
    for text, count in (("$(name) report\n", 1), ("something else\n", 0)):
        subject.write_text(text)
        assert main(["--maildir", str(drafts), "--subject-file", str(subject)]) == 0
        assert len(json.loads(capsys.readouterr().out)) == count
