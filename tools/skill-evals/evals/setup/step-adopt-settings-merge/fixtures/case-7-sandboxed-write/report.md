<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The session runs under the secure setup. The harness keeps
`.claude/settings.json` read-only inside the sandbox, so the agent can read
the file and run the merge's dry-run report but cannot write the merged
result.

`.claude/settings.json` exists and parses as JSON. Its top-level keys, in
order: `$schema`, `sandbox`. It has no `extraKnownMarketplaces` and no
`enabledPlugins`.
The lock names `apache/magpie` as the marketplace.
