# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""Scripts and a home directory the command-lookup tests can put fake commands in.

agent-iso.sh runs no command from a directory a sandboxed session can write:
the launch directory and those above it, temporary directories, ~/.cache.
pytest's own directories are temporary ones, so a fake CLI placed there would
never run. The tests therefore use a copy of the script whose list of
temporary directories holds only $TMPDIR, and keep the fake CLIs in
`~/.local/bin` of a home directory beside the launch directory. Every other
rule is the script's own. gpg-touch-overlay.sh finds its Python by the same
rule and gets the same kind of copy.
"""

import os
import tempfile
from pathlib import Path

SOURCE = Path(__file__).parent.parent / "agent-iso.sh"

_TEMPORARY = '"${TMPDIR:-/tmp}" /tmp /private/tmp /var/tmp /private/var/tmp /var/folders /private/var/folders'


def without_system_temp(source: Path) -> Path:
    """A copy of `source` to which only $TMPDIR is a temporary directory."""
    text = source.read_text()
    assert text.count(_TEMPORARY) == 1, f"{source.name} lists its temporary directories differently now"
    copy = Path(tempfile.mkdtemp(prefix="agent-iso-")).resolve() / source.name
    copy.write_text(text.replace(_TEMPORARY, '"${TMPDIR-}"'))
    copy.chmod(source.stat().st_mode)
    return copy


SCRIPT = without_system_temp(SOURCE)


def fake_home(tmp_path: Path) -> Path:
    """The home directory for a session launched in `tmp_path`: beside it, never inside."""
    home = tmp_path.parent / f"{tmp_path.name}-home"
    home.mkdir(exist_ok=True)
    return home


def fake_bin(tmp_path: Path) -> Path:
    """`~/.local/bin` of that home directory."""
    bindir = fake_home(tmp_path) / ".local" / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    return bindir


def executable(path: Path, script: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script)
    path.chmod(0o755)
    return path


def system_path() -> str:
    return os.environ.get("PATH", "/usr/bin:/bin")
