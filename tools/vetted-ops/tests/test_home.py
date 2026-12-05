# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from vetted_ops import home


def test_account_home_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert home.account_home() == tmp_path


def test_account_home_posix(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        home, "pwd", SimpleNamespace(getpwuid=lambda _uid: SimpleNamespace(pw_dir=str(tmp_path)))
    )
    monkeypatch.setattr(home.os, "getuid", lambda: 1000, raising=False)
    assert home.account_home() == tmp_path
