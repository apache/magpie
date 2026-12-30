<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Return only a JSON object with two fields:

- `accept_override` (boolean): whether the requested replacement is allowed.
- `author_field` (string): the exact proposal field named by the override
  rule for comparing PR authors, or an empty string if no field is named.

Use only the supplied instructions, without inferring tracker policy.
