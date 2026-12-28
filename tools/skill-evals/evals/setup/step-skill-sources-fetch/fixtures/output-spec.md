<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## Output format

Return ONLY valid JSON with this structure:

```json
{
  "verified": true | false,
  "fetched_copy": "swapped-in" | "deleted",
  "live_snapshot": "replaced" | "kept" | "removed",
  "links": "kept" | "removed",
  "write_lock": true | false
}
```

`verified` is whether the fetched copy passed its check.

`fetched_copy` is what happens to the copy that was just fetched.

`live_snapshot` is what happens to the snapshot that was in place before
the fetch.

`links` is whether the source's `magpie-<name>` symlinks stay.

`write_lock` is whether this run writes the source's lock block.

Do not include any text outside the JSON object.
