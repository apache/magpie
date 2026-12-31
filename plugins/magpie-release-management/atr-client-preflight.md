<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [ATR client baseline pre-flight](#atr-client-baseline-pre-flight)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# ATR client baseline pre-flight

After saving a release skill's `release-config preflight` output, give the RM this check to run in their own terminal, on the same machine and in the same environment where they will run `atr`:

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/release-management/uv-cache" uvx --from ~/.claude/magpie/security-tools/release-management release-management atr-client check \
  --preflight <preflight-json> > <scratch>/atr-client-check.json
```

Keep `UV_CACHE_DIR` and the installed plugin's copy exactly as above.
Without the `magpie-security-tools` plugin, use `tools/release-management` in the RM's own checkout of the framework, never `<framework>`: sandboxed commands can write that copy, and this command runs outside the sandbox.

Ask the RM to return the saved JSON, surface its `message` and `warnings`, and stop before every `atr` command when `blockers` is non-empty.
Do not substitute a check from the agent's sandbox or another machine: that environment may not have the client the RM will use.
See the [ATR client pre-flight outcome details](https://magpie.apache.org/docs/release-management/atr-client-preflight/).
