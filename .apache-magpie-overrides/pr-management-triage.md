# Override: pr-management-triage

## Two committer approvals before a PR is merge-ready

The framework default for `pr-management-triage` treats a PR as
approved once one approval is present.
This project requires two.

Source: `CONTRIBUTING.md` line 42:
"Every pull request needs approvals from two committers before it may be merged."

Why this adopter deviates: the project's written contribution policy
sets the merge bar at two committer approvals.
The triage skill must not report a PR as ready to merge on a single approval.

Upstreamable: no. This is specific to this project's policy.
