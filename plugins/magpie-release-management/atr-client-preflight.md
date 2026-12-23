<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# ATR client baseline pre-flight

After saving a release skill's `release-config preflight` output, give the RM this check to run in their own terminal, on the same machine and in the same environment where they will run `atr`:

```bash
uv run --project <framework>/tools/release-management release-management atr-client check \
  --preflight <preflight-json> > <scratch>/atr-client-check.json
```

Ask the RM to return the saved JSON, surface its `message` and `warnings`, and stop before every `atr` command when `blockers` is non-empty.
Do not substitute a check from the agent's sandbox or another machine: that environment may not have the client the RM will use.
See the [ATR client pre-flight outcome details](https://magpie.apache.org/docs/release-management/atr-client-preflight/).
