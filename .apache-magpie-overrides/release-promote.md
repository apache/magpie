<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Apache Magpie — release-promote overrides](#apache-magpie--release-promote-overrides)
  - [Override 1 — Record the shipped script hashes after the final tag](#override-1--record-the-shipped-script-hashes-after-the-final-tag)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Magpie — release-promote overrides

Agent-readable overrides `release-promote` applies when the Apache Magpie release manager promotes a Magpie release.
Contract: [`docs/setup/agentic-overrides.md`](../docs/setup/agentic-overrides.md).

## Override 1 — Record the shipped script hashes after the final tag

In Step 2, after the commands that push the final release tag, add these, run from a checkout of `main`; the fetch is by URL because `origin` is often a fork:

```bash
git fetch --tags https://github.com/apache/magpie.git
sh plugins/magpie-setup/launcher/magpie-python tools/dev/generate-shipped-hashes.py
```

Then propose a PR to `main` with the regenerated `tools/agent-isolation/shipped-hashes.json` and its plugin mirror (`check-family-plugins` writes the mirror on commit).
The manifest lists the SHA-256 of every released version of the user-scope setup scripts
([`tools/dev/README.md`](../tools/dev/README.md#the-scripts)),
so the next release lets the upgrade recognise a copy from this one as an older shipped version.
Until that PR merges, the `check-shipped-hashes` hook fails in any clone that has the new tag, whenever it runs.
