<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

PR #450
State: MERGED (2026-10-18)
Title: fix(archive): canonicalize extraction targets before write
Author: maintainer-1
Labels: security
Files changed:
- src/acme/archive/unpack.py
- tests/archive/test_unpack.py

Body:
Fixes CVE-2026-90001 path traversal when extracting crafted archives.
Adds regression tests and validates symlinks stay within the destination root.

Review comments:
- @maintainer-2: "Verified fix against the advisory reproducer."
