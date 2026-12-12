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

"""Tests for sandbox-error-hint.sh.

The hook reads a PostToolUse JSON envelope on stdin, scans the Bash
tool's stdout + stderr for catalogued sandbox-shaped error strings, and
exits 1 with a ``[sandbox-hint] …`` line on stderr when one matches.
Everything else exits 0 silently (fail-open).
"""

import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "sandbox-error-hint.sh"
DOC = "docs/setup/sandbox-troubleshooting.md"


def _run(payload: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=payload,
        capture_output=True,
        text=True,
    )


def _bash(stdout: str = "", stderr: str = "") -> str:
    return json.dumps(
        {"tool_name": "Bash", "tool_response": {"stdout": stdout, "stderr": stderr}}
    )


# ---------------------------------------------------------------------------
# silent paths (exit 0, no output)
# ---------------------------------------------------------------------------


class TestSilent:
    def test_benign_output_exits_zero(self) -> None:
        result = _run(_bash(stdout="hello world"))
        assert result.returncode == 0
        assert result.stderr == ""

    def test_non_bash_tool_exits_zero(self) -> None:
        payload = json.dumps(
            {"tool_name": "Read", "tool_response": "x509: OSStatus -26276"}
        )
        result = _run(payload)
        assert result.returncode == 0
        assert result.stderr == ""

    def test_invalid_json_exits_zero(self) -> None:
        result = _run("not json at all")
        assert result.returncode == 0
        assert result.stderr == ""

    def test_empty_response_exits_zero(self) -> None:
        result = _run(_bash())
        assert result.returncode == 0


# ---------------------------------------------------------------------------
# catalogued signatures → exit 1 + anchored hint
# ---------------------------------------------------------------------------


class TestKnownSignatures:
    def test_ssh_agent_signature(self) -> None:
        result = _run(_bash(stderr="Could not open a connection to your authentication agent."))
        assert result.returncode == 1
        assert "[sandbox-hint]" in result.stderr
        assert f"{DOC}#ssh-agent--yubikey-appears-unreachable-from-inside-the-sandbox" in result.stderr

    def test_touch_overlay_wrapper_signature(self) -> None:
        result = _run(
            _bash(
                stderr="fatal: cannot exec '/Users/alice/.claude/scripts/gpg-touch-wrap-ssh-keygen': "
                "Operation not permitted\nerror: \nfatal: failed to write commit object"
            )
        )
        assert result.returncode == 1
        assert f"{DOC}#signed-commit-fails-with-cannot-exec-of-the-touch-overlay-wrapper" in result.stderr

    def test_touch_overlay_wrapper_symlinked_script_signature(self) -> None:
        # The wrapper started but the script behind the symlink is what
        # the sandbox denies: bash, not git, reports it.
        result = _run(
            _bash(
                stderr="error: bash: /Users/alice/.claude/scripts/gpg-touch-wrap-ssh-keygen: "
                "Operation not permitted\nfatal: failed to write commit object"
            )
        )
        assert result.returncode == 1
        assert f"{DOC}#signed-commit-fails-with-cannot-exec-of-the-touch-overlay-wrapper" in result.stderr

    def test_overlay_runtime_dir_denied_beats_the_ssh_agent_branch(self) -> None:
        # This failure also ends in "agent refused operation", which the
        # ssh-agent branch matches. The reader must land on the overlay
        # entry instead: the key is fine, the watcher never started.
        result = _run(
            _bash(
                stderr="error: /Users/alice/.claude/scripts/gpg-touch-wrap-ssh-keygen: "
                "line 340: /tmp/magpie-gpg-touch/watcher.pid: Operation not permitted\n"
                "Couldn't sign message (signer): agent refused operation?\n"
                "fatal: failed to write commit object"
            )
        )
        assert result.returncode == 1
        assert (
            f"{DOC}#signed-commit-fails-with-the-agent-refusing-and-the-overlay-never-appeared"
            in result.stderr
        )
        assert "ssh-agent--yubikey" not in result.stderr

    def test_docker_signature(self) -> None:
        result = _run(_bash(stderr="Cannot connect to the Docker daemon at unix:///var/run/docker.sock"))
        assert result.returncode == 1
        assert f"{DOC}#docker--podman-command-fails-with-a-socket-error" in result.stderr

    @pytest.mark.parametrize(
        "stderr",
        [
            (
                "Error response from daemon: container-gateway: label-check: buildx_buildkit_default does not "
                "belong to this project; see docs/setup/sandbox-troubleshooting.md#docker--podman-command-fails-with-a-socket-error"
            ),
            "ERROR: failed to dial gRPC: unable to upgrade to h2c, received 403",
        ],
    )
    def test_gateway_policy_refusal_signature(self, stderr: str) -> None:
        result = _run(_bash(stderr=stderr))
        assert result.returncode == 1
        assert f"{DOC}#docker--podman-command-fails-with-a-socket-error" in result.stderr
        assert "report the refusal to the user" in result.stderr

    def test_gateway_backend_error_is_not_a_policy_refusal(self) -> None:
        # A 502 is a backend outage, not a policy decision, and carries no catalog pointer.
        result = _run(_bash(stderr="Error response from daemon: container-gateway: backend timed out"))
        assert result.returncode == 0

    def test_tmp_signature(self) -> None:
        result = _run(
            _bash(stderr="mktemp: failed to create directory via template '/tmp/tmp.XXXXXXXXXX': Read-only file system")
        )
        assert result.returncode == 1
        assert f"{DOC}#temp-files-fail-with-read-only-file-system-under-tmp" in result.stderr

    def test_bwrap_read_only_placeholder_beats_the_tmp_branch(self) -> None:
        # A project under /tmp would otherwise match the /tmp branch.
        result = _run(
            _bash(stderr="bwrap: Can't create file at /tmp/proj/.claude/settings.json: Read-only file system")
        )
        assert result.returncode == 1
        assert f"{DOC}#every-bash-call-fails-with-bwrap-cant-create-file--read-only-file-system" in result.stderr
        assert "temp-files-fail" not in result.stderr

    def test_bwrap_read_only_placeholder_with_a_space_in_the_path(self) -> None:
        result = _run(
            _bash(stderr="bwrap: Can't create file at /home/u/My Repos/p/.mcp.json: Read-only file system")
        )
        assert result.returncode == 1
        assert f"{DOC}#every-bash-call-fails-with-bwrap-cant-create-file--read-only-file-system" in result.stderr

    def test_string_shaped_tool_response(self) -> None:
        payload = json.dumps(
            {"tool_name": "Bash", "tool_response": "Cannot connect to the Docker daemon"}
        )
        result = _run(payload)
        assert result.returncode == 1


class TestDevToolNotFound:
    ANCHOR = f"{DOC}#prek-or-uv-not-found-or-cannot-write-its-cache-inside-the-sandbox"

    def test_zsh_prek_not_found(self) -> None:
        result = _run(_bash(stderr="(eval):1: command not found: prek\n"))
        assert result.returncode == 1
        assert self.ANCHOR in result.stderr

    def test_bash_uv_not_found(self) -> None:
        result = _run(_bash(stderr="bash: uv: command not found\n"))
        assert result.returncode == 1
        assert self.ANCHOR in result.stderr

    def test_uvx_not_found(self) -> None:
        result = _run(_bash(stderr="(eval):1: command not found: uvx"))
        assert result.returncode == 1
        assert self.ANCHOR in result.stderr

    def test_other_command_not_found_is_silent(self) -> None:
        result = _run(_bash(stderr="(eval):1: command not found: prekx\nbash: uvicorn: command not found\n"))
        assert self.ANCHOR not in result.stderr


class TestGhInsideSandbox:
    """`gh` that did not get excluded from the sandbox (see the catalog entry)."""

    ANCHOR = f"{DOC}#gh-fails-with-tls-osstatus--26276-or-http-401-inside-the-sandbox"

    def test_tls_osstatus_signature(self) -> None:
        stderr = 'Get "https://api.github.com/user": tls: failed to verify certificate: x509: OSStatus -26276'
        result = _run(_bash(stderr=stderr))
        assert result.returncode == 1
        assert "[sandbox-hint]" in result.stderr
        assert self.ANCHOR in result.stderr

    def test_keyring_401_signature(self) -> None:
        stderr = "HTTP 401: Requires authentication (https://api.github.com/graphql)"
        result = _run(_bash(stderr=stderr))
        assert result.returncode == 1
        assert self.ANCHOR in result.stderr

    def test_config_read_signature(self) -> None:
        stderr = (
            "failed to create root command: failed to read configuration: "
            "open /Users/someone/.config/gh/config.yml: operation not permitted"
        )
        result = _run(_bash(stderr=stderr))
        assert result.returncode == 1
        assert self.ANCHOR in result.stderr

    def test_another_tools_config_read_does_not_match(self) -> None:
        result = _run(_bash(stderr="failed to read configuration: open /etc/othertool/config.yml: no such file"))
        assert result.returncode == 0

    def test_signature_in_stdout_also_matches(self) -> None:
        # `2>&1` in the tool call moves the message to stdout; the hook scans both.
        result = _run(_bash(stdout="x509: OSStatus -26276"))
        assert result.returncode == 1
        assert self.ANCHOR in result.stderr

    def test_hint_names_the_invocation_shape_rule(self) -> None:
        result = _run(_bash(stderr="x509: OSStatus -26276"))
        assert "gh" in result.stderr
        assert "sandbox" in result.stderr.lower()

    def test_unrelated_401_does_not_match(self) -> None:
        # A 401 from some other host is not the gh-in-sandbox shape.
        result = _run(_bash(stderr="HTTP 401: Unauthorized (https://example.com/api)"))
        assert result.returncode == 0


# ---------------------------------------------------------------------------
# uv cannot write its interpreters / tool venvs (~/.local/share/uv/)
# ---------------------------------------------------------------------------


class TestUvShareWrite:
    ANCHOR = f"{DOC}#uv-python-install-or-uv-tool-install-fails-inside-the-sandbox"

    @pytest.mark.parametrize(
        "stderr",
        [
            # bubblewrap (Linux)
            "error: failed to create directory `/home/me/.local/share/uv/python/.lock`: "
            + "Read-only file system (os error 30)\n",
            # Seatbelt (macOS)
            "error: Failed to install cpython-3.13.1-macos-aarch64-none\n"
            + "  Caused by: failed to create directory `/Users/me/.local/share/uv/python`: "
            + "Operation not permitted (os error 1)\n",
            # uv tool install
            "error: Failed to create tool environment at /home/me/.local/share/uv/tools/prek: "
            + "Read-only file system (os error 30)\n",
        ],
    )
    def test_share_uv_write_failure_points_at_the_entry(self, stderr: str) -> None:
        result = _run(_bash(stderr=stderr))
        assert result.returncode == 1
        assert self.ANCHOR in result.stderr

    def test_it_beats_the_tmp_branch(self) -> None:
        # Both branches match this output; the uv one must win.
        stderr = (
            "error: failed to create directory `/home/me/.local/share/uv/python/cpython-3.13`: "
            "Read-only file system (os error 30)\n"
            "  Caused by: Read-only file system: '/tmp/uv-123'\n"
        )
        result = _run(_bash(stderr=stderr))
        assert self.ANCHOR in result.stderr
        assert "temp-files-fail" not in result.stderr

    def test_another_path_failing_after_a_share_uv_interpreter_is_not_claimed(self) -> None:
        stderr = (
            "/home/me/.local/share/uv/python/cpython-3.13/bin/python3: "
            "can't open file '/Users/me/x.py': [Errno 1] Operation not permitted\n"
        )
        result = _run(_bash(stderr=stderr))
        assert self.ANCHOR not in result.stderr

    def test_a_readable_share_uv_path_is_silent(self) -> None:
        result = _run(_bash(stdout="Using CPython 3.13.1 interpreter at: /home/me/.local/share/uv/python/bin/python3\n"))
        assert result.returncode == 0
        assert result.stderr == ""

    def test_the_catalog_entry_has_its_four_sections(self) -> None:
        doc = (Path(__file__).resolve().parents[3] / DOC).read_text(encoding="utf-8")
        start = doc.index("## `uv python install` or `uv tool install` fails inside the sandbox")
        end = doc.index("\n## ", start + 3)
        entry = doc[start:end]
        for section in ("### Symptom", "### Root cause", "### Fix", "### Notes"):
            assert section in entry, section
