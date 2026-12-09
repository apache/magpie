# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""The container gateway runs on Linux and macOS hosts only, so its tests do not collect on Windows."""

import sys

collect_ignore_glob = ["*.py"] if sys.platform == "win32" else []
