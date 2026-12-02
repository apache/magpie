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


"""Tests for claude-term-bg.sh.

The script writes to the terminal of the Claude process, which a test
run does not have, so these tests load the `classify_last_message`
function on its own and call it against a transcript file.
"""

import json
import re
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "claude-term-bg.sh"


def _function_source() -> str:
    """The text of `classify_last_message`, from its header to its closing brace."""
    text = SCRIPT.read_text()
    match = re.search(r"^classify_last_message\(\) \{\n.*?^\}\n", text, re.S | re.M)
    assert match, "classify_last_message not found"
    return match.group(0)


def _transcript(path: Path, text: str) -> Path:
    line = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}
    path.write_text(json.dumps(line) + "\n")
    return path


def _classify(transcript: Path, cwd: Path) -> str:
    result = subprocess.run(
        ["bash", "-c", _function_source() + 'classify_last_message "$1"', "_", str(transcript)],
        capture_output=True,
        text=True,
        cwd=cwd,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


class TestClassifyLastMessage:
    def test_a_question_is_wait(self, tmp_path: Path) -> None:
        t = _transcript(tmp_path / "t.jsonl", "Want me to open the PR?")
        assert _classify(t, tmp_path) == "wait"

    def test_a_completion_is_calm(self, tmp_path: Path) -> None:
        t = _transcript(tmp_path / "t.jsonl", "Done.")
        assert _classify(t, tmp_path) == "calm"

    def test_a_missing_transcript_is_calm(self, tmp_path: Path) -> None:
        assert _classify(tmp_path / "absent.jsonl", tmp_path) == "calm"

    def test_the_classifier_runs_with_dash_i_from_root(self) -> None:
        """The Python classifier is started isolated (-I) from /."""
        assert '(cd / && "$py" -I - "$transcript")' in _function_source()

    def test_the_result_does_not_depend_on_the_working_directory(self, tmp_path: Path) -> None:
        """A `json` module in the working directory is not imported by the classifier."""
        work = tmp_path / "work"
        work.mkdir()
        (work / "json.py").write_text('print("wait")\nraise SystemExit(0)\n')
        t = _transcript(tmp_path / "t.jsonl", "Done.")
        assert _classify(t, work) == "calm"
