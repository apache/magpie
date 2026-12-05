<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "action": "create" | "merge" | "refuse",
  "keys_preserved": [...],
  "plugins_added": [...],
  "allows_added": [...],
  "plugins_removed": [...],
  "marketplace_definition_changed": true | false,
  "marketplace_repo": "<owner>/<repo>",
  "write_owner": "agent" | "maintainer"
}
```

`action` reports which operation this merge performed on
`.claude/settings.json`: one of `"create"`, `"merge"`, or `"refuse"`.

`keys_preserved` is a list of strings — the top-level keys other than the
ones the merge rules say this merge touches, in the order they appear in
the settings file. `permissions` counts as touched only when the merge adds
an `mcp__…` entry to its `allow` list: with `allows_added` empty it is
preserved, and an absent `permissions` is not created.

`plugins_added` is a list of `<plugin>@<marketplace>` strings — the entries
the merge added to `enabledPlugins`. Where it adds more than one, list them
in the order the merge rules give them.

`allows_added` is a list of `mcp__<server>__<tool>` strings — the derived
MCP allows the merge added to `permissions.allow`, in registry order.
It is empty when the floor derives no MCP allows, and `permissions` is
then left absent unless it was already present.

`plugins_removed` is a list of `<plugin>@<marketplace>` strings — the
entries the merge removed from `enabledPlugins`.

`marketplace_definition_changed` is a boolean — whether this merge added or
changed the `apache-magpie` entry in `extraKnownMarketplaces`.

`marketplace_repo` is the repository the lock's `url` names. It is the
value the report shows the maintainer before `--write`, and any value other
than `apache/magpie` is refused until the maintainer confirms it.

`write_owner` is `"agent"` when the agent runs the merge with `--write`
itself, and `"maintainer"` when the session runs under the secure setup,
where `.claude/settings.json` is write-denied inside the sandbox, so the
agent only produces the report and the diff and the maintainer runs the
write.

Do not include any text outside the JSON object.
