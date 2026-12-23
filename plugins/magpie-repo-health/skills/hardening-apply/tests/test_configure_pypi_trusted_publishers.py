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
"""The registration script's input handling, without a browser or the network."""

import argparse
import signal
import sys
import tempfile
import unittest
import unittest.mock
from collections.abc import Callable
from pathlib import Path
from typing import override

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import configure_pypi_trusted_publishers as script

PUBLISHER = script.Publisher("example", "project", "publish-pypi.yml", "pypi-publish")


class InputsTest(unittest.TestCase):
    def test_publisher_values_are_checked(self) -> None:
        self.assertEqual(
            script.checked_publisher("example", "project", "publish-pypi.yml", "pypi-publish"), PUBLISHER
        )
        for bad in (
            ("example org", "project", "publish-pypi.yml", "pypi-publish"),
            ("example", "a/b", "publish-pypi.yml", "pypi-publish"),
            ("example", "project", "publish-pypi.sh", "pypi-publish"),
            ("example", "project", "publish-pypi.yml", "py pi"),
        ):
            with self.assertRaises(SystemExit):
                script.checked_publisher(*bad)

    def test_selection_sorts_dedupes_and_narrows(self) -> None:
        names = ["b-pkg", "a-pkg", "c-pkg", "a-pkg"]
        self.assertEqual(script.select_distributions(names, [], None), ["a-pkg", "b-pkg", "c-pkg"])
        self.assertEqual(script.select_distributions(names, [], "b-pkg"), ["b-pkg", "c-pkg"])
        self.assertEqual(script.select_distributions(names, ["c-pkg"], None), ["c-pkg"])

    def test_selection_refuses_unknown_and_bad_names(self) -> None:
        for names, only, start in (
            ([], [], None),
            (["a"], ["b"], None),
            (["a"], [], "b"),
            (["a/../b"], [], None),
        ):
            with self.assertRaises(SystemExit):
                script.select_distributions(names, only, start)

    def test_packages_file_skips_blanks_and_comments(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "packages.txt"
            path.write_text("# released\nexample-core\n\nexample-cli  # the CLI\n", encoding="utf-8")
            self.assertEqual(script.read_packages_file(path), ["example-core", "example-cli"])

    def test_retry_after(self) -> None:
        self.assertEqual(script.parse_retry_after("120"), 120.0)
        self.assertEqual(script.parse_retry_after("-5"), 0.0)
        self.assertIsNone(script.parse_retry_after(None))
        self.assertIsNone(script.parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT"))

    def test_publisher_is_found_only_with_all_three_parts(self) -> None:
        listed = "GitHub example/project publish-pypi.yml pypi-publish"
        self.assertTrue(script.lists_publisher(listed, PUBLISHER))
        self.assertFalse(script.lists_publisher("GitHub example/project publish-pypi.yml (any)", PUBLISHER))
        self.assertFalse(
            script.lists_publisher("GitHub example/other publish-pypi.yml pypi-publish", PUBLISHER)
        )


class DryRunTest(unittest.TestCase):
    def test_dry_run_opens_no_browser(self) -> None:
        with (
            unittest.mock.patch.object(script, "is_on_pypi", side_effect=lambda name: name != "example-new"),
            unittest.mock.patch("builtins.print") as printed,
        ):
            code = script.main(
                [
                    "--owner", "example", "--repository", "project",
                    "--workflow", "publish-pypi.yml", "--environment", "pypi-publish",
                    "--package", "example-core", "--package", "example-new", "--dry-run",
                ]
            )  # fmt: skip
        self.assertEqual(code, 0)
        output = "\n".join(str(call.args[0]) for call in printed.call_args_list)
        self.assertIn(
            "would configure https://pypi.org/manage/project/example-core/settings/publishing/", output
        )
        self.assertIn("not on PyPI example-new: add a pending publisher", output)
        self.assertNotIn("playwright", sys.modules)


class ProfileTest(unittest.TestCase):
    """Where the browser profile, which holds the PyPI login, lives and when it goes away."""

    @override
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.opened: list[Path] = []
        self.mode = 0

    def _run(self, *extra: str, during: BaseException | Callable[..., None] | None = None) -> str:
        """Run ``main`` with a stand-in browser that writes to its profile; return what it printed."""

        def launch(profile: str, **_: object) -> unittest.mock.MagicMock:
            path = Path(profile)
            path.mkdir(parents=True, exist_ok=True)
            self.opened.append(path)
            self.mode = path.stat().st_mode & 0o777
            (path / "Cookies").write_text("login", encoding="utf-8")
            context = unittest.mock.MagicMock()
            context.pages[0].url = "https://pypi.org/manage/projects/"
            return context

        api = unittest.mock.MagicMock()
        api.sync_playwright.return_value.__enter__.return_value.chromium.launch_persistent_context = launch
        api.sync_playwright.return_value.__exit__.return_value = False
        with (
            unittest.mock.patch.dict(
                sys.modules, {"playwright": unittest.mock.MagicMock(), "playwright.sync_api": api}
            ),
            unittest.mock.patch.object(Path, "home", return_value=self.home),
            unittest.mock.patch.object(script, "is_on_pypi", return_value=True),
            unittest.mock.patch.object(script, "process", side_effect=during, return_value=None),
            unittest.mock.patch("builtins.print") as printed,
        ):
            try:
                script.main(
                    [
                        "--owner", "example", "--repository", "project",
                        "--workflow", "publish-pypi.yml", "--environment", "pypi-publish",
                        "--package", "example-core", *extra,
                    ]
                )  # fmt: skip
            finally:
                self.output = "\n".join(str(call.args[0]) for call in printed.call_args_list)
        return self.output

    def test_the_default_profile_is_private_and_removed(self) -> None:
        output = self._run()
        (profile,) = self.opened
        self.assertEqual(profile.parent, self.home / ".config" / "apache-magpie")
        self.assertEqual(self.mode, 0o700)
        self.assertFalse(profile.exists())
        self.assertFalse((self.home / ".cache").exists())
        self.assertNotIn("rm -rf", output)

    def test_the_default_profile_is_removed_after_an_error_or_an_interrupt(self) -> None:
        for raised in (RuntimeError("browser closed"), KeyboardInterrupt(), SystemExit(143)):
            with self.subTest(raised=raised), self.assertRaises(type(raised)):
                self._run(during=raised)
            self.assertFalse(self.opened[-1].exists())

    def test_a_termination_signal_removes_the_profile(self) -> None:
        before = signal.getsignal(signal.SIGTERM)

        def terminate(*_: object) -> None:
            signal.raise_signal(signal.SIGTERM)

        with self.assertRaises(SystemExit):
            self._run(during=terminate)
        self.assertFalse(self.opened[-1].exists())
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_a_profile_that_cannot_be_removed_is_named(self) -> None:
        with (
            unittest.mock.patch.object(script.shutil, "rmtree"),
            unittest.mock.patch.object(script.time, "sleep"),
        ):
            output = self._run()
        self.assertIn(f"rm -rf {self.opened[0]}", output)

    def test_a_chosen_profile_is_kept_and_said_to_be(self) -> None:
        chosen = self.home / "chosen"
        output = self._run("--profile-dir", str(chosen))
        self.assertEqual(self.opened, [chosen])
        self.assertTrue((chosen / "Cookies").exists())
        self.assertIn(f"Your PyPI login stays in {chosen}", output)

    def test_an_earlier_default_profile_is_reported_and_left_alone(self) -> None:
        earlier = self.home / ".cache" / "pypi-trusted-publishers"
        earlier.mkdir(parents=True)
        for extra in ((), ("--dry-run",)):
            self.assertIn(f"rm -rf {earlier}", self._run(*extra))
            self.assertTrue(earlier.exists())


class RateLimitTest(unittest.TestCase):
    def _args(self, **overrides: float) -> argparse.Namespace:
        values = {"rate_limit_wait": 1.0, "max_rate_limit_retries": 2, "max_wait": 10.0, "delay": 0.0}
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_a_long_retry_after_stops_at_that_project(self) -> None:
        report = script.Report()
        with (
            unittest.mock.patch.object(script, "configure", side_effect=script.RateLimited(7200.0)),
            unittest.mock.patch("builtins.print"),
        ):
            stopped = script.process(object(), ["a-pkg", "b-pkg"], PUBLISHER, report, self._args())
        self.assertEqual(stopped, "a-pkg")

    def test_a_short_wait_retries_the_same_project(self) -> None:
        calls = []

        def configure(page, name, publisher, report):
            calls.append(name)
            if len(calls) == 1:
                raise script.RateLimited(0.0)
            report.added.append(name)

        report = script.Report()
        with (
            unittest.mock.patch.object(script, "configure", side_effect=configure),
            unittest.mock.patch("builtins.print"),
        ):
            stopped = script.process(object(), ["a-pkg"], PUBLISHER, report, self._args())
        self.assertIsNone(stopped)
        self.assertEqual(calls, ["a-pkg", "a-pkg"])
        self.assertEqual(report.added, ["a-pkg"])

    def test_one_failure_does_not_stop_the_others(self) -> None:
        def configure(page, name, publisher, report):
            if name == "a-pkg":
                raise RuntimeError("form error\nmore")
            report.added.append(name)

        report = script.Report()
        with (
            unittest.mock.patch.object(script, "configure", side_effect=configure),
            unittest.mock.patch("builtins.print"),
        ):
            stopped = script.process(object(), ["a-pkg", "b-pkg"], PUBLISHER, report, self._args())
        self.assertIsNone(stopped)
        self.assertEqual(report.failed, {"a-pkg": "form error"})
        self.assertEqual(report.added, ["b-pkg"])


if __name__ == "__main__":
    unittest.main()
