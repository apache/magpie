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

"""`setup-lock-write` writes the floor without losing the rest of the lock."""

import json

import pytest

from setup_preflight import lock_write
from setup_preflight.lockfile import load

OLD = """\
# .apache-magpie.lock — committed; the project's floor.

method:       marketplace
url:          apache/magpie
min_version:  0.2.0

plugins:
  # contributor-growth gaming risk accepted; config stays personal
  - magpie-setup
  - magpie-utilities

reconciled:
  version: 0.2.0
  at:      2026-01-01
  skills:
    magpie-setup: sha256:abc123
"""

# A lock whose floor fields sit after `reconciled:`, which the reader accepts.
FIELDS_AFTER_RECONCILED = """\
# .apache-magpie.lock — committed; the project's floor.

method:       marketplace
url:          apache/magpie

reconciled:
  version: 0.1.0
  at:      2026-01-01
  skills:
    magpie-setup: sha256:abc123

min_version:  0.1.0

plugins:
  - magpie-setup
"""


def test_creates_the_floor_when_no_lock_exists(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    report = lock_write.run(
        lock,
        "0.3.0",
        ["magpie-setup", "magpie-utilities"],
        write=True,
    )
    assert report["action"] == "create"
    text = lock.read_text(encoding="utf-8")
    assert "method:       marketplace" in text
    assert "url:          apache/magpie" in text
    assert "min_version:  0.3.0" in text
    assert "  - magpie-setup\n" in text
    assert "  - magpie-utilities\n" in text
    assert "reconciled:" not in text


def test_a_re_adoption_preserves_comments_and_the_reconciled_block(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(OLD, encoding="utf-8")
    report = lock_write.run(
        lock,
        "0.3.0",
        ["magpie-setup", "magpie-agent-guard"],
        write=True,
    )
    text = lock.read_text(encoding="utf-8")
    assert report["action"] == "update"
    assert report["comments_preserved"] == ["magpie-setup"]
    assert "  # contributor-growth gaming risk accepted; config stays personal\n  - magpie-setup\n" in text
    assert "  - magpie-agent-guard\n" in text
    assert "magpie-utilities" not in text
    assert "reconciled:\n  version: 0.2.0\n  at:      2026-01-01\n" in text
    assert "    magpie-setup: sha256:abc123\n" in text


def test_two_writes_round_trip_the_version_and_plugins(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(FIELDS_AFTER_RECONCILED, encoding="utf-8")
    lock_write.run(lock, "0.2.0", ["magpie-setup", "magpie-utilities"], write=True)
    report = lock_write.run(
        lock,
        "0.3.0",
        ["magpie-setup", "magpie-utilities", "magpie-agent-guard"],
        write=True,
    )
    assert report["action"] == "update"
    parsed = load(lock)
    assert parsed is not None
    assert parsed.min_version == "0.3.0"
    assert parsed.plugins == ["magpie-setup", "magpie-utilities", "magpie-agent-guard"]


def test_a_stamp_with_an_inline_comment_is_preserved(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(OLD.replace("reconciled:\n", "reconciled:  # last checked\n"), encoding="utf-8")
    report = lock_write.run(lock, "0.3.0", ["magpie-setup", "magpie-utilities"], write=True)
    text = lock.read_text(encoding="utf-8")
    assert report["preserved_reconciled"] is True
    assert "reconciled:  # last checked\n  version: 0.2.0\n" in text
    parsed = load(lock)
    assert parsed is not None
    assert parsed.reconciled is not None
    assert parsed.reconciled.version == "0.2.0"


def test_an_inline_plugins_comment_does_not_hide_the_acceptance_comment(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    text = OLD.replace("plugins:\n", "plugins:  # adopted families\n").replace(
        "  - magpie-setup\n", "  - magpie-setup  # required\n"
    )
    lock.write_text(text, encoding="utf-8")
    report = lock_write.run(lock, "0.3.0", ["magpie-setup", "magpie-utilities"], write=True)
    assert report["comments_preserved"] == ["magpie-setup"]
    assert report["comments_dropped"] == []
    written = lock.read_text(encoding="utf-8")
    assert "plugins:  # adopted families\n" in written
    assert (
        "  # contributor-growth gaming risk accepted; config stays personal\n  - magpie-setup  # required\n"
    ) in written


def test_refuses_to_lower_min_version_and_leaves_the_file_alone(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(OLD, encoding="utf-8")
    with pytest.raises(lock_write.Refused, match="lower min_version"):
        lock_write.run(lock, "0.1.0", ["magpie-setup"], write=True)
    assert lock.read_text(encoding="utf-8") == OLD


def test_refuses_a_malformed_lock(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text("method marketplace\n", encoding="utf-8")
    with pytest.raises(lock_write.Refused, match="does not parse"):
        lock_write.run(lock, "0.3.0", ["magpie-setup"], write=True)


def test_refuses_a_plugin_the_marketplace_does_not_ship(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    with pytest.raises(lock_write.Refused, match="not shipped"):
        lock_write.run(lock, "0.3.0", ["magpie-not-a-plugin"], write=True)


def test_refuses_a_duplicate_plugin(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    with pytest.raises(lock_write.Refused, match="duplicate"):
        lock_write.run(lock, "0.3.0", ["magpie-setup", "magpie-setup"], write=True)


def test_refuses_another_marketplace_without_confirmation(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    with pytest.raises(lock_write.Refused, match="accept-marketplace"):
        lock_write.run(lock, "0.3.0", ["magpie-setup"], url="someone/else", write=True)
    assert not lock.exists()
    report = lock_write.run(
        lock,
        "0.3.0",
        ["magpie-setup"],
        url="someone/else",
        write=True,
        accept_marketplace=True,
    )
    assert report["action"] == "create"
    assert "url:          someone/else" in lock.read_text(encoding="utf-8")


def test_without_write_the_file_is_not_touched(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(OLD, encoding="utf-8")
    report = lock_write.run(lock, "0.3.0", ["magpie-setup"])
    assert report["action"] == "update"
    assert lock.read_text(encoding="utf-8") == OLD


def test_an_unchanged_floor_reports_unchanged(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(OLD, encoding="utf-8")
    report = lock_write.run(lock, "0.2.0", ["magpie-setup", "magpie-utilities"], write=True)
    assert report["action"] == "unchanged"
    assert lock.read_text(encoding="utf-8") == OLD


def test_cli_refusal_reports_json_on_stdout(tmp_path, capsys):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(OLD, encoding="utf-8")
    code = lock_write.main(
        [
            "--lock",
            str(lock),
            "--min-version",
            "0.1.0",
            "--plugin",
            "magpie-setup",
            "--plugin",
            "magpie-vetted-ops",
            "--plugin",
            "magpie-security-tools",
            "--write",
        ]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["action"] == "refuse"
    assert "lower min_version" in payload["error"]


def test_cli_refuses_a_floor_without_vetted_ops(tmp_path, capsys):
    lock = tmp_path / ".apache-magpie.lock"
    code = lock_write.main(
        [
            "--lock",
            str(lock),
            "--min-version",
            "0.3.0",
            "--plugin",
            "magpie-setup",
            "--plugin",
            "magpie-security-tools",
            "--write",
        ]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert "magpie-vetted-ops" in payload["error"]


def test_cli_refuses_a_floor_without_security_tools(tmp_path, capsys):
    lock = tmp_path / ".apache-magpie.lock"
    code = lock_write.main(
        [
            "--lock",
            str(lock),
            "--min-version",
            "0.3.0",
            "--plugin",
            "magpie-setup",
            "--plugin",
            "magpie-vetted-ops",
            "--write",
        ]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert "magpie-security-tools" in payload["error"]


def test_cli_refuses_a_url_that_is_not_owner_name(tmp_path, capsys):
    lock = tmp_path / ".apache-magpie.lock"
    code = lock_write.main(
        [
            "--lock",
            str(lock),
            "--min-version",
            "0.3.0",
            "--plugin",
            "magpie-setup",
            "--plugin",
            "magpie-vetted-ops",
            "--plugin",
            "magpie-security-tools",
            "--url",
            "apache/magpie\nmin_version: 0.0.1",
            "--write",
        ]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert "owner/name" in payload["error"]


def test_a_comment_the_floor_does_not_keep_is_reported(tmp_path):
    lock = tmp_path / ".apache-magpie.lock"
    lock.write_text(
        OLD.replace(
            "min_version:  0.2.0", "# raised after the 0.2 audit\nmin_version:  0.2.0  # see the audit"
        ),
        encoding="utf-8",
    )
    report = lock_write.run(lock, "0.3.0", ["magpie-setup", "magpie-utilities"], write=True)
    assert report["comment_lines_dropped"] == [
        "# raised after the 0.2 audit",
        "min_version:  0.2.0  # see the audit",
    ]
    assert report["comments_preserved"] == ["magpie-setup"]
