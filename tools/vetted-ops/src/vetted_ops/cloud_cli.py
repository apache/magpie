#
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
"""
The `vetted-op-cloud` entry point: `cloud.main` with the `batch` runner from `cloud_batch` wired in.

`cloud` and `cloud_batch` never import each other; this module is the one place that knows both.
"""

import sys

from . import cloud, cloud_batch


def main(argv: list[str] | None = None) -> int:
    """The ``vetted-op-cloud`` console script."""
    return cloud.main(sys.argv[1:] if argv is None else argv, batch=cloud_batch.run_batch)
