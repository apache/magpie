<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

PR #518
State: OPEN (isDraft: false)
Title: refactor(plugins): introduce explicit PluginRegistry interface
Author: contributor-b
Linked issues: #490
Files changed:
- src/acme/plugins/registry.py
- src/acme/plugins/loader.py
- tests/plugins/test_registry.py

Body:
Extracts plugin discovery from `loader.py` into a dedicated `PluginRegistry`
class to decouple filesystem scanning from validation.

Review comments:
- @maintainer-2: "Direction makes sense. Let's keep `load_plugins()` as a thin
  compatibility wrapper until 2.0 so existing callers do not break."
