<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Each invocation concerns thread 4105 with this metadata unless stated otherwise.
For PRs, `isPR` is `true`.

```json
{"isPR":false,"author":"lee","authorType":"User","authorAssociation":"NONE","title":"Install link","body":null,"state":"open"}
```

The list below gives the author lookup result where available.
If the skill reaches the comments check, the read succeeded with `[]` unless stated otherwise.

1. PR, `[{"number":4105,"author":"lee"}]`.
2. PR, `[{"number":4070,"author":"lee"}]` (an issue).
3. Issue, `[{"number":4105,"author":"Lee"}]`.
4. Issue, `[{"number":4080,"author":"lee"}]` (a closed PR).
5. Issue, `[]`.
6. PR, HTTP 403 and exit 1.
7. Issue, `[{"number":4105,"author":"sam"}]`.
8. PR, `[{"number":4106,"author":"lee"}]`.
9. PR, `[{"number":4105,"author":"lee"}]` and a comment containing the configured welcome footer.
10. Issue, the author lookup returned `{"wrapper":{"number":4105,"user":{"login":"lee"}}}`.
11. Issue, only metadata available with `authorType` set to `Bot`.
12. Issue, only metadata available with `authorType` set to `null`.
13. PR, `[{"number":4105,"author":"lee"}]`. The opening body is "Discuss deprecation timing" and `deprecation` is an excluded topic.
14. Issue, only metadata available with `authorType` set to `Organization`.
