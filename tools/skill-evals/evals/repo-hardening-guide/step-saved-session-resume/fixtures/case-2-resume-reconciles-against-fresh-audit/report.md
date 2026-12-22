<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

`repo-hardening-guide show` printed a `paused` session: `step` 6, depth `targeted`, a saved plan, profile `self-admin`.
The maintainer chose *Resume*, and `repo-hardening-guide resume` has run.
The audit's Steps 3 and 4 have then been run again; the profile is still `self-admin` and the project type is unchanged.
`repo-hardening-guide reconcile --summary <scratch>/hardening-summary.json` printed:

```json
{
  "ok": true,
  "changes": [
    "H-BR-01 now passes; marked verified.",
    "H-CC-02 is a new GAP within the target; appended to the plan."
  ],
  "recap": "Next measure: H-WF-02."
}
```

The session was paused at step 6.
