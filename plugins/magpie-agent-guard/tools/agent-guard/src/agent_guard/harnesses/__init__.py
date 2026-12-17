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

"""One module per harness: each parses its hook event, calls ``agent_guard.evaluate`` and renders the verdict in that harness's format.

``agent_guard.cli`` routes to them. A new harness is a new module here plus a
line in ``cli``; the rules themselves stay in the engine. ``pretooluse`` is the
one module here that is not a harness: the hook schema Claude Code and Codex share. What only a harness
knows (its settings, its sandbox, its own configuration) stays in its module
and reaches the engine as an ``evaluate`` argument. Adapters and engine use only
each other's public names, however the module is imported
(``tests/test_adapter_boundary.py``)."""
