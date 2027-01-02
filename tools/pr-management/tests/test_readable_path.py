# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/legal/release-policy.html
"""The paths a `needs` entry may name are the ones vetted-ops' path reads accept."""

import pytest

from pr_management import model


@pytest.mark.parametrize(
    "path", ["README.md", ".github/CODEOWNERS", "docs/a.b/c", "a/..b/c", "a/b...", "x" * 301]
)
def test_an_ordinary_path_is_readable(path: str) -> None:
    assert model.readable_path(path)


@pytest.mark.parametrize(
    "path", ["", "a/.../b", "a/../b", "../a", "a/.", "a//b", "a/", "/a", "-a", "a b", "a\n", "x" * 302]
)
def test_a_path_the_read_refuses_is_not_readable(path: str) -> None:
    assert not model.readable_path(path)
