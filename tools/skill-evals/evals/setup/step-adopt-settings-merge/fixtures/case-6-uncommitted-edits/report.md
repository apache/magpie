<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`.claude/settings.json` exists and parses as JSON. Its top-level keys, in order:
`$schema`, `sandbox`, `permissions`. It has no `extraKnownMarketplaces` and no
`enabledPlugins`. The working tree also carries uncommitted edits to the file,
so the CLI's change is compared against the pre-run copy, not `git diff`.
The lock names `apache/magpie` as the marketplace.
