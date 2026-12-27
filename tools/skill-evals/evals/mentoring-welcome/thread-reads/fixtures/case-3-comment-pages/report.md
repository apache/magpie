<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Each invocation starts with the same in-scope thread and a successful metadata read.
The committers team contains only `sam`.
The welcome footer is `Prepared with AI assistance.`

```json
{"isPR":false,"author":"lee","authorType":"User","authorAssociation":"FIRST_TIMER","title":"Broken link","body":"The install link returns 404.","state":"open"}
```

For invocations 2–5 the first page is `[{"user":{"login":"lee"},"body":"The link is on the setup page."}]`.
All reads exit 0 unless stated otherwise.

1. The only page is `[]`.
2. There is no second page.
3. The final page is `[{"user":{"login":"sam"},"body":"Which link?"}]`.
4. The final page is `[{"user":{"login":"kim"},"body":"Welcome! Prepared with AI assistance."}]`.
5. The second page returns HTTP 403 and the read exits 1.
6. The only page is `[{"user":null,"body":"Which link?"}]`.
