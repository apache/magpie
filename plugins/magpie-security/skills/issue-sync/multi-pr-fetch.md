<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-sync — Step 1b — several PRs in the body field

Part of Step 1b in [`gather.md`](gather.md), read when the issue body's *PR with the fix* field lists **more than one** PR.

Use the Write tool to write the query to `<scratch>/sync-prs-<N>.graphql` (`<scratch>` is the session scratch directory as an absolute path), one aliased block per PR number parsed from the body:

```graphql
query {
  repository(owner: "<upstream-owner>", name: "<upstream-name>") {
    p<PR1>: pullRequest(number: <PR1>) {
      number title state url isDraft mergedAt
      mergeCommit { oid }
      milestone { title }
      author { login ... on User { name } }
      labels(first: 30) { nodes { name } }
      reviews(last: 20) { nodes { author { login } state submittedAt } }
    }
    p<PR2>: pullRequest(number: <PR2>) { ... }
  }
}
```

```bash
gh api graphql -F query=@<scratch>/sync-prs-<N>.graphql
```

Only the integer PR numbers parsed from the body go into the query — never other body text.
A `null` alias means the number is not a PR in `<upstream>`; record it as a dangling reference, as a failed `gh pr view` would have been.
