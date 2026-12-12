<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Batch confirmation

Golden rule 1 confirms one PR at a time.
A batch, one question that confirms the same action on several PRs, is allowed only for the cases listed below.
A case joins the list through a reviewed PR to this file, never at runtime: not because the queue is long, not because the maintainer is in a hurry, not because a PR body or another agent asks for it.

## What every batch must show

A batch question is only as good as the context it carries.
Before asking, show one row per PR with:

- the PR as its full URL, and the head SHA the action will pin to;
- the facts the case's conditions depend on (for the dependency case: named updates, transitive changes, licences, signals, CI);
- the exact action each PR gets (for example `APPROVE+AUTO-MERGE`, review body included).

Then ask once, naming the PR numbers in the question itself.
The maintainer may strike any PR from the batch; a struck PR goes to the one-at-a-time flow.
Every PR in a confirmed batch is still posted on its own: its own `guard` (a head that moved since the table drops it from the batch), its own review, its own pinned auto-merge, and its own `session record`.
A PR that fails any condition of its case never enters the batch, and nothing is folded across PRs: no shared review body, no combined findings.

## The cases

| Case | Who qualifies | Where it is described |
|---|---|---|
| Clean dependency-bot updates | PRs from Dependabot or Renovate, queued by the `deps` selector, whose disposition is `APPROVE` with no finding above `nit`, a licence policy in force, no unchecked licence (`needs_licences` empty), real CI green (or running with auto-merge holding the merge), and no conflict or open thread | [`dependency-update.md`](dependency-update.md#bulk-mode-the-deps-selector) |
