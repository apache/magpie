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

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import scan_ci_runners


class ResolveRetiredLabelsTest(unittest.TestCase):
    def test_no_configured_labels_uses_built_in_list(self) -> None:
        self.assertEqual(
            scan_ci_runners.resolve_retired_labels([]), frozenset(scan_ci_runners.RETIRED_LABELS)
        )
        self.assertEqual(
            scan_ci_runners.resolve_retired_labels(None), frozenset(scan_ci_runners.RETIRED_LABELS)
        )

    def test_configured_labels_extend_built_in_list(self) -> None:
        labels = scan_ci_runners.resolve_retired_labels([" Ubuntu-22.04 ", "my-old-runner", ""])
        self.assertEqual(
            labels, frozenset(scan_ci_runners.RETIRED_LABELS) | {"ubuntu-22.04", "my-old-runner"}
        )

    def test_blank_configured_labels_leave_built_in_list(self) -> None:
        self.assertEqual(
            scan_ci_runners.resolve_retired_labels(["  "]), frozenset(scan_ci_runners.RETIRED_LABELS)
        )


class RetiredLabelsInJobTest(unittest.TestCase):
    def test_matches_runs_on_against_given_labels(self) -> None:
        job = {"runs-on": "my-old-runner"}
        self.assertEqual(
            scan_ci_runners.retired_labels_in_job(job, frozenset({"my-old-runner"})), {"my-old-runner"}
        )
        default = frozenset(scan_ci_runners.RETIRED_LABELS)
        self.assertEqual(scan_ci_runners.retired_labels_in_job(job, default), set())

    def test_matrix_runner_values_are_checked(self) -> None:
        job = {
            "runs-on": "${{ matrix.os }}",
            "strategy": {"matrix": {"os": ["ubuntu-latest", "ubuntu-20.04"]}},
        }
        default = frozenset(scan_ci_runners.RETIRED_LABELS)
        self.assertEqual(scan_ci_runners.retired_labels_in_job(job, default), {"ubuntu-20.04"})
        self.assertEqual(
            scan_ci_runners.retired_labels_in_job(job, frozenset({"ubuntu-latest"})), {"ubuntu-latest"}
        )

    def test_self_hosted_jobs_are_skipped(self) -> None:
        job = {"runs-on": ["self-hosted", "ubuntu-20.04"]}
        self.assertEqual(scan_ci_runners.retired_labels_in_job(job, frozenset({"ubuntu-20.04"})), set())


class ParserTest(unittest.TestCase):
    def test_retired_label_is_repeatable(self) -> None:
        args = scan_ci_runners.build_parser().parse_args(
            ["retired", "--repo", "apache/example", "--retired-label", "a", "--retired-label", "b"]
        )
        self.assertEqual(args.retired_label, ["a", "b"])

    def test_retired_label_defaults_to_empty(self) -> None:
        args = scan_ci_runners.build_parser().parse_args(["all", "--owner", "apache"])
        self.assertEqual(args.retired_label, [])


if __name__ == "__main__":
    unittest.main()
