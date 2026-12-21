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
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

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
