# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
"""The local tracker opens files through directory descriptors, which Windows does not support."""

import sys

collect_ignore_glob = ["*.py"] if sys.platform == "win32" else []
