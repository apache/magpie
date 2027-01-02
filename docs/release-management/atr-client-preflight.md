<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [ATR client baseline pre-flight](#atr-client-baseline-pre-flight)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# ATR client baseline pre-flight

The ATR client has no released version whose number identifies its code yet.
Until it does, `atr_client_min_commit` in `<project-config>/release-management-config.md` records the oldest client commit a project's release workflow supports.

After saving a release skill's `release-config preflight` output, give the RM this check to run in their own terminal, on the same machine and in the same environment where they will run `atr`:

```bash
UV_CACHE_DIR="$HOME/.local/share/apache-magpie/release-management/uv-cache" uvx --from ~/.claude/magpie/security-tools/release-management release-management atr-client check \
  --preflight <preflight-json> > <scratch>/atr-client-check.json
```

Keep `UV_CACHE_DIR` and the installed plugin's copy exactly as above.
Without the `magpie-security-tools` plugin, use `tools/release-management` in the RM's own checkout of the framework, never `<framework>`: sandboxed commands can write that copy, and this command runs outside the sandbox.

The command reads uv's tool directory, finds the `apache-trusted-releases` distribution's `apache_trusted_releases-*.dist-info/direct_url.json`, and compares its `vcs_info.commit_id` with the configured baseline through GitHub's public compare API.
It does not use the RM's ATR credentials.
Do not substitute a check from the agent's sandbox or another machine: that environment may not have the client the RM will use.
Ask the RM to return the saved JSON, surface its `message` and `warnings`, and stop before every `atr` command when `blockers` is non-empty.
A Step 0 report without the checker result is not itself a blocker because the check is given before the first `atr` command.

- `ahead` or `identical` passes.
- `behind` or `diverged` blocks and prints `uv tool install --force "apache-trusted-releases @ git+https://github.com/apache/tooling-releases-client"`.
- An absent client, missing receipt, invalid baseline, non-canonical receipt origin, or receipt without `vcs_info.commit_id` blocks because the installed code cannot be shown to meet the floor.
- Compare HTTP 404 or 422 blocks as `blocked-unverifiable-commit`: the baseline may be wrong, or the installed commit may not exist in `apache/tooling-releases-client`.
- Network errors, timeouts, rate limits (HTTP 403 or 429), server errors, and other unavailable or inconclusive compare responses warn; surface the manual-check URL before continuing.
- An unset, empty, or template-placeholder baseline skips the check and says so.
