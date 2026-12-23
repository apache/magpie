#!/usr/bin/env -S uv run --script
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
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "playwright>=1.49",
# ]
# ///
"""
Add one GitHub trusted publisher to many PyPI projects, by filling in each project's "Publishing" form.

PyPI has no API to manage the trusted publishers of an existing project, so this script opens each
project's publishing settings in a browser window, logged in as you, and fills in the GitHub form.
You log in yourself, with your second factor; the script never sees your password. The browser
profile that holds the login is temporary and removed at the end, so each run asks you to log in,
unless you name a directory to keep it in with ``--profile-dir``. You must be an owner of each project.
A package owner runs it on their own machine; an agent never runs it.

The publisher is the upload workflow the hardening-apply skill drafted: the repository, the workflow
file name and the environment, all as the drafted owner steps give them. For example:

    uv run configure_pypi_trusted_publishers.py --owner example --repository project \\
        --workflow publish-pypi.yml --environment pypi-publish \\
        --package example-core --package example-cli --dry-run

or with ``--packages-file`` naming a file of distribution names, one per line. ``--dry-run`` lists what
it would change and opens no browser. Projects that already have the publisher are skipped, so the
script can be re-run after a failure. Projects are handled in alphabetical order; ``--start-from``
resumes at a given one. It uses Google Chrome; pass ``--channel chromium`` after
``uv run --with playwright playwright install chromium`` to use Playwright's browser.

PyPI limits how many trusted publishers one account may add in a period and answers further attempts
with HTTP 429 and a ``Retry-After`` header. The script then waits and retries the same project, unless
PyPI asks it to wait longer than ``--max-wait``; the limit can reset only once a day. When it gives up,
it stops and prints the ``--start-from`` argument that resumes where it stopped, for the same owner the
next day or for another owner.

Adapted from the script Apache Airflow used for its provider packages.
"""

from __future__ import annotations

import argparse
import contextlib
import re
import shlex
import shutil
import signal
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Generator
from dataclasses import dataclass, field
from pathlib import Path

PYPI = "https://pypi.org"

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_WORKFLOW = re.compile(r"^[A-Za-z0-9._-]+\.ya?ml$")
_ENVIRONMENT = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
#: A PyPI project name (PEP 508 name), as it appears in the project's URL.
_DISTRIBUTION = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")


@dataclass(frozen=True)
class Publisher:
    owner: str
    repository: str
    workflow: str
    environment: str

    def describe(self) -> str:
        return f"{self.owner}/{self.repository}, workflow {self.workflow}, environment {self.environment}"


@dataclass
class Report:
    added: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    not_on_pypi: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


class RateLimited(Exception):
    """PyPI refused the change because the account added too many trusted publishers recently."""

    def __init__(self, retry_after: float | None):
        super().__init__("PyPI rate limit: too many trusted publisher registrations")
        self.retry_after = retry_after


def checked_publisher(owner: str, repository: str, workflow: str, environment: str) -> Publisher:
    for value, pattern, what in (
        (owner, _OWNER, "--owner (a GitHub user or organisation)"),
        (repository, _REPOSITORY, "--repository (the repository name, without the owner)"),
        (workflow, _WORKFLOW, "--workflow (a workflow file name such as publish-pypi.yml)"),
        (environment, _ENVIRONMENT, "--environment (an environment name)"),
    ):
        if not pattern.fullmatch(value):
            raise SystemExit(f"{what}: {value!r} is not valid")
    return Publisher(owner, repository, workflow, environment)


def select_distributions(names: list[str], only: list[str], start_from: str | None) -> list[str]:
    """The distribution names to handle, unique and sorted, narrowed by ``--only`` and ``--start-from``."""
    unique = sorted(set(names))
    bad = [name for name in unique if not _DISTRIBUTION.fullmatch(name)]
    if bad:
        raise SystemExit(f"Not a distribution name: {', '.join(bad)}")
    if not unique:
        raise SystemExit("Name the distributions with --package or --packages-file")
    if start_from:
        if start_from not in unique:
            raise SystemExit(f"Not one of the given distributions: {start_from}")
        unique = [name for name in unique if name >= start_from]
    if only:
        unknown = sorted(set(only) - set(unique))
        if unknown:
            raise SystemExit(f"Not one of the given distributions: {', '.join(unknown)}")
        unique = [name for name in unique if name in only]
    return unique


def read_packages_file(path: Path) -> list[str]:
    """Distribution names from a file, one per line; blank lines and ``#`` comments are skipped."""
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            names.append(line)
    return names


def is_on_pypi(name: str) -> bool:
    try:
        with urllib.request.urlopen(f"{PYPI}/pypi/{name}/json", timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def publishing_url(name: str) -> str:
    return f"{PYPI}/manage/project/{name}/settings/publishing/"


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a ``Retry-After`` header given in seconds; None if absent or given as a date."""
    try:
        return max(float(value), 0.0) if value else None
    except ValueError:
        return None


def lists_publisher(text: str, publisher: Publisher) -> bool:
    """Whether a project's publishing page text shows this GitHub publisher."""
    return (
        f"{publisher.owner}/{publisher.repository}" in text
        and publisher.workflow in text
        and publisher.environment in text
    )


def wait_for_reauthentication(page, url: str) -> None:
    """PyPI asks for the password again before some changes; let the user give it in the browser."""
    while "/account/reauthenticate" in page.url or "/account/login" in page.url:
        input(
            "PyPI asks you to log in or confirm your password in the browser. Do it there, then press Enter here."
        )
        page.goto(url)


def is_rate_limited(page, status: int | None) -> bool:
    if status == 429:
        return True
    return "too many" in page.locator("body").inner_text().lower()


def has_publisher(page, publisher: Publisher) -> bool:
    return lists_publisher(page.locator("main").inner_text(), publisher)


def add_publisher(page, name: str, publisher: Publisher) -> None:
    form = page.locator("form").filter(has=page.locator("input[name='workflow_filename']")).first
    form.locator("input[name='owner']").fill(publisher.owner)
    form.locator("input[name='repository']").fill(publisher.repository)
    form.locator("input[name='workflow_filename']").fill(publisher.workflow)
    form.locator("input[name='environment']").fill(publisher.environment)
    with page.expect_response(lambda r: r.request.method == "POST") as response_info:
        form.locator("[type='submit']").first.click()
    response = response_info.value
    page.wait_for_load_state("load")
    if is_rate_limited(page, response.status):
        raise RateLimited(parse_retry_after(response.headers.get("retry-after")))
    wait_for_reauthentication(page, publishing_url(name))
    if not has_publisher(page, publisher):
        errors = page.locator(".notification-bar--danger, .form-errors, .form-error").all_inner_texts()
        raise RuntimeError("; ".join(e.strip() for e in errors if e.strip()) or "the publisher is not listed")


def configure(page, name: str, publisher: Publisher, report: Report) -> None:
    url = publishing_url(name)
    response = page.goto(url)
    if response is not None and response.status == 429:
        raise RateLimited(parse_retry_after(response.headers.get("retry-after")))
    wait_for_reauthentication(page, url)
    if response is not None and response.status in (403, 404):
        report.failed[name] = f"HTTP {response.status}: are you an owner of the project?"
        return
    if has_publisher(page, publisher):
        report.present.append(name)
        print(f"present {name}")
        return
    add_publisher(page, name, publisher)
    report.added.append(name)
    print(f"added   {name}")


def report_lines(report: Report) -> list[str]:
    lines = [
        (
            f"Added: {len(report.added)}, already present: {len(report.present)}, "
            f"not on PyPI: {len(report.not_on_pypi)}, failed: {len(report.failed)}"
        )
    ]
    lines += [
        f"  not on PyPI {name}: add a pending publisher before its first release"
        for name in report.not_on_pypi
    ]
    lines += [f"  failed {name}: {reason}" for name, reason in report.failed.items()]
    return lines


def process(
    page, names: list[str], publisher: Publisher, report: Report, args: argparse.Namespace
) -> str | None:
    """Configure each project in turn; return the project it stopped at, if it did not finish."""
    for name in names:
        wait = args.rate_limit_wait
        for attempt in range(args.max_rate_limit_retries + 1):
            try:
                configure(page, name, publisher, report)
            except RateLimited as e:
                if attempt == args.max_rate_limit_retries:
                    print(f"rate limited {name}: giving up after {attempt} waits")
                    return name
                delay = e.retry_after if e.retry_after is not None else wait
                wait *= 2
                if delay > args.max_wait:
                    print(
                        f"rate limited {name}: PyPI asks to wait {delay / 3600:.1f} h, "
                        f"longer than --max-wait ({args.max_wait / 60:.0f} min)"
                    )
                    return name
                print(f"rate limited {name}: waiting {delay / 60:.1f} min (Ctrl-C stops)")
                try:
                    time.sleep(delay)
                except KeyboardInterrupt:
                    return name
                continue
            except KeyboardInterrupt:
                return name
            except Exception as e:
                report.failed[name] = str(e).splitlines()[0] if str(e) else type(e).__name__
                print(f"failed  {name}: {report.failed[name]}")
            break
        time.sleep(args.delay)
    return None


def _exit_on_signal(number: int, frame: object) -> None:
    raise SystemExit(128 + number)


@contextlib.contextmanager
def browser_profile(chosen: Path | None) -> Generator[Path]:
    """The browser profile: the directory the user chose, which is kept, or a new private one.

    The new one lies under ``~/.config/apache-magpie``, where Magpie keeps credentials and which the
    agent sandbox does not let commands read. It is removed however the run ends, Ctrl-C, a closed
    terminal and ``kill`` included.
    """
    if chosen is not None:
        print(f"Your PyPI login stays in {chosen} after this run. Delete the directory when you are done.")
        yield chosen
        return
    parent = Path.home() / ".config" / "apache-magpie"
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    signals = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    previous = {number: signal.signal(number, _exit_on_signal) for number in signals}
    profile = Path(tempfile.mkdtemp(prefix="pypi-browser-", dir=parent))
    try:
        yield profile
    finally:
        # The browser may still be writing for a moment after it was told to close.
        for _ in range(10):
            shutil.rmtree(profile, ignore_errors=True)
            if not profile.exists():
                break
            time.sleep(0.5)
        else:
            print(
                f"Could not remove the browser profile with your PyPI login. Run: rm -rf {shlex.quote(str(profile))}"
            )
        for number, handler in previous.items():
            signal.signal(number, handler)


def report_earlier_profile() -> None:
    """Name the profile directory that earlier versions kept the login in, if it is still there."""
    earlier = Path.home() / ".cache" / "pypi-trusted-publishers"
    if earlier.exists():
        print(
            f"An earlier version of this script kept your PyPI login in {earlier}. It is no longer used. "
            f"Close its browser window, then run: rm -rf {shlex.quote(str(earlier))}"
        )


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--owner", required=True, help="GitHub owner of the repository that uploads")
    p.add_argument("--repository", required=True, help="repository name, without the owner")
    p.add_argument("--workflow", required=True, help="the upload workflow's file name, e.g. publish-pypi.yml")
    p.add_argument("--environment", required=True, help="the upload environment, e.g. pypi-publish")
    p.add_argument("--package", action="append", default=[], metavar="DISTRIBUTION", help="a PyPI project")
    p.add_argument("--packages-file", type=Path, help="a file of PyPI project names, one per line")
    p.add_argument("--only", nargs="+", default=[], metavar="DISTRIBUTION", help="configure only these")
    p.add_argument("--start-from", metavar="DISTRIBUTION", help="skip the projects that sort before this one")
    p.add_argument("--dry-run", action="store_true", help="list the projects without opening a browser")
    p.add_argument("--channel", default="chrome", help="Playwright browser channel (default: chrome)")
    p.add_argument(
        "--profile-dir",
        type=Path,
        help="keep the browser profile, with your PyPI login, in this directory "
        "(default: a temporary profile, removed at the end)",
    )
    p.add_argument("--delay", type=float, default=1.0, help="seconds to wait between projects")
    p.add_argument(
        "--rate-limit-wait",
        type=float,
        default=600.0,
        help="seconds to wait after HTTP 429 when PyPI sends no Retry-After; doubles on each retry",
    )
    p.add_argument(
        "--max-rate-limit-retries", type=int, default=3, help="waits for one project before stopping"
    )
    p.add_argument(
        "--max-wait", type=float, default=3600.0, help="stop instead of waiting longer than this many seconds"
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    publisher = checked_publisher(args.owner, args.repository, args.workflow, args.environment)
    names = list(args.package)
    if args.packages_file:
        names += read_packages_file(args.packages_file)
    names = select_distributions(names, args.only, args.start_from)
    report_earlier_profile()
    report = Report()
    on_pypi = []
    for name in names:
        if is_on_pypi(name):
            on_pypi.append(name)
        else:
            report.not_on_pypi.append(name)
    print(f"{len(names)} distributions, {len(on_pypi)} on PyPI. Publisher to add: {publisher.describe()}.")

    if args.dry_run:
        for name in on_pypi:
            print(f"  would configure {publishing_url(name)}")
        print("\n".join(report_lines(report)))
        return 0

    from playwright.sync_api import sync_playwright

    with browser_profile(args.profile_dir) as profile, sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile), channel=args.channel, headless=False
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(f"{PYPI}/manage/projects/")
        wait_for_reauthentication(page, f"{PYPI}/manage/projects/")
        stopped_at = process(page, on_pypi, publisher, report, args)
        context.close()

    print("\n".join(report_lines(report)))
    if stopped_at:
        print(f"\nStopped at {stopped_at}. Resume with the same arguments and --start-from {stopped_at}")
        return 1
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
