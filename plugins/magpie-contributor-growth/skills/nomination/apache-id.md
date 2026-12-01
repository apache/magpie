<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache ID for a `pmc` target

   For a `pmc` target, ask the nominator once: *"Do you know
   this contributor's Apache ID? (Enter to skip)"* When the
   Apache Projects MCP is reachable (recorded
   `apache_projects_mcp: reachable` in Step 1), verify a supplied
   ID with `mcp__apache-projects__get_person(<apache_id>)` — an
   empty / not-found result means the ID is wrong; if the
   nominator did not supply one, try
   `mcp__apache-projects__search_people(<real_name>)` and offer
   any single confident match for confirmation (never auto-adopt
   a guess). Fall back to
   `https://people.apache.org/committer.cgi?<apache_id>` (a 404
   means the ID is wrong) only when the MCP is unreachable on a
   non-mandatory (non-ASF) configuration. If not supplied or
   unverifiable, set `<apache_id>` to
   `[APACHE ID UNKNOWN — verify before sending]`.
