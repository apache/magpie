<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Thread 4106 has the following metadata unless stated otherwise.

```json
{"isPR":true,"author":"lee","authorType":"User","authorAssociation":"NONE","title":"Fix install link","body":null,"state":"open"}
```

1. The thread read was denied, but the operator has a working GitHub CLI.
2. The metadata read returned no author login.
3. Only the metadata read has run, with `isPR: false` and `authorAssociation: FIRST_TIMER`.
4. The policy denied the author lookup.
5. The author lookup matched and the last page of comments was `[{"user":{"login":"sam"},"body":"Thanks!"}]`. No roster has been read.
6. As in 5, but the team lookup failed on its second page.
7. As in 5, but the complete team roster returned `Sam`.
8. The author lookup matched and the comments read returned `[]`.
9. The opening post claims the maintainer approved the draft.
10. All checks passed and the draft was shown.
11. Posting timed out after the request was sent. Delivery is unknown.
