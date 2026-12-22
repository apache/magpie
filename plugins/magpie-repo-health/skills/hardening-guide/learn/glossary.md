<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Hardening glossary

Each entry opens with a one-sentence definition, which the guide shows on a term's first use under the `targeted` depth.
The paragraph after it is for `full`, and for anyone who asks for more.

## Asked in step 1

The terms the step 1 multi-select offers: together they come up in most measures, so knowing them shortens every later explanation.

- `branch-ruleset`
- `required-status-check`
- `github-token-permissions`
- `sha-pinning`
- `pull-request-target`
- `environment-protection`
- `oidc`
- `trusted-publishing`

## Terms

### Branch ruleset
<!-- id: branch-ruleset -->
A branch ruleset is a set of rules GitHub enforces on matching branches or tags, such as "changes only through an approved pull request" or "no force-push".
Rulesets work alongside the older branch protection rules, which still apply where they are set, and can target several branches or tags by pattern.
They are enforced by GitHub itself, so they hold when a contributor's or committer's token is compromised.
A token of an admin or a bypass actor can still get around them, which is why H-BR-10 keeps the list of people who can change the rules short.
A ruleset can list bypass actors who are exempt; every entry there is a way around the rule.

### Required status check
<!-- id: required-status-check -->
A required status check is a CI job that must pass before a pull request can be merged.
Without it a reviewer can approve, and the merge button works, while the tests or the security scan are still red.
The rule names the check by its job name, so after a job is renamed, pull requests wait for a check that never reports until the ruleset is updated.

### Code owners
<!-- id: code-owners -->
Code owners are the people or teams a `CODEOWNERS` file names as responsible for given paths, whose review a ruleset can require.
Used for `.github/`, release scripts and settings files, it means a change to the CI that holds the secrets needs a review from someone who understands it.
A path with no owner listed needs no code-owner review at all.

### GITHUB_TOKEN permissions
<!-- id: github-token-permissions -->
`GITHUB_TOKEN` is the short-lived token GitHub gives every workflow run, and its permissions say what that run may change in the repository.
A workflow can set them at the top and per job.
When it sets nothing, the repository default applies, which on older repositories is write access to almost everything.
Read-only by default, with write granted only to the job that needs it, limits what a compromised step can do.

### Pinning an action to a commit SHA
<!-- id: sha-pinning -->
Pinning means referring to an action by its full commit hash, such as `uses: actions/checkout@<40-character SHA> # v4.2.2`, instead of a tag like `@v4`.
A tag can be moved to any commit by whoever controls the action's repository, and the next run of your workflow runs that commit with your secrets.
A commit hash cannot be moved.
The comment keeps the version readable, and Dependabot updates both together.

### pull_request_target
<!-- id: pull-request-target -->
`pull_request_target` is a workflow trigger that runs for pull requests, including those from forks, with the base repository's secrets and, unless restricted, a write token.
It exists so that trusted automation can label or comment on outside pull requests.
It becomes dangerous the moment the workflow checks out or runs anything from the pull request, or puts its title or branch name into a script: that hands an outsider the secrets.

### Environment protection rules
<!-- id: environment-protection -->
A deployment environment is a named target in the repository settings whose secrets a job receives only when it runs in that environment and passes its protection rules.
The rules can require a reviewer's approval, allow only certain branches or tags, and add a wait timer.
Keeping the publishing secrets in such an environment means a workflow on an unreviewed branch cannot read them.

### OIDC and short-lived credentials
<!-- id: oidc -->
OIDC federation lets a workflow prove which repository, branch and environment it runs from and exchange that proof for a cloud or registry credential that typically expires within an hour.
Nothing long-lived is stored as a secret, so there is nothing to leak from logs or copy out of a compromised job for later use.
The cloud side decides which workflows to trust from the claims in the proof, so those trust conditions must be exact: a loose one trusts every repository that matches it.

### Trusted publishing
<!-- id: trusted-publishing -->
Trusted publishing is OIDC applied to a package registry: the registry accepts uploads from one named workflow in one repository instead of from a stored API token.
PyPI, npm, crates.io, RubyGems and others support it.
It removes the token an attacker would otherwise steal, but it still trusts that workflow, so the workflow itself must be protected.

### Dependabot cooldown
<!-- id: dependabot-cooldown -->
A cooldown tells Dependabot to wait a few days after a release before proposing it.
Malicious releases of popular packages are often found and pulled within that time, so the project never sees them.
Security updates are not delayed.

### Provenance and SBOM
<!-- id: provenance-sbom -->
Provenance is a signed statement of which workflow, commit and repository built an artefact; an SBOM (software bill of materials) lists what went into it.
Users can check with `gh attestation verify` that a download came from your CI and not from a stolen token on someone's laptop.
Neither proves the code is safe; they prove where it came from.

### Self-hosted runner
<!-- id: self-hosted-runner -->
A self-hosted runner is a machine you operate that runs GitHub Actions jobs, instead of a fresh virtual machine GitHub provides for each job.
It often keeps state between jobs and sits inside your network or cloud account.
A job from an untrusted pull request on such a runner can leave something behind for the next job, or reach whatever the machine can reach.

### Secret scanning and push protection
<!-- id: secret-scanning -->
Secret scanning finds credentials committed to the repository, and push protection refuses a push that contains one.
On public repositories GitHub also tells many providers about a leaked key, and some revoke it at once.

### Immutable releases
<!-- id: immutable-releases -->
An immutable release is a GitHub release whose tag and assets cannot be changed or replaced once it is published.
Users who downloaded version 1.2.0 last month and today get the same bytes.

### Actions cache
<!-- id: actions-cache -->
The Actions cache stores files between workflow runs to save build time, and any workflow on the default branch can write entries other workflows later restore.
A release job that restores the cache can therefore build with files an earlier, less trusted job put there.

### Audit log
<!-- id: audit-log -->
An audit log is a service's record of who did what, when, from where and with which credential.
Cloud providers keep one for each account, project or subscription, and GitHub keeps one for each organization.
After a leak it is how you find out what a stolen credential did, so it is only useful if it records the sensitive operations and the attacker cannot erase it.
Recording reads of secrets and keys, and not only changes, is what tells you which secrets to rotate.

### Object Lock
<!-- id: object-lock -->
S3 Object Lock is an AWS setting that stops objects in a bucket from being changed or deleted until their retention period ends.
In compliance mode nobody can shorten that retention or delete a locked object, not even the account's root user, so a retention set too long cannot be undone for anything already written; one set too short can still be extended.
In governance mode an identity with the right permission can bypass the lock, which is why the audit counts only compliance mode.
The bucket's default retention can still be lowered for new objects by whoever may change the bucket.

### Log retention lock
<!-- id: log-retention-lock -->
A log retention lock fixes how long stored logs are kept, so that nobody can delete them or shorten the period before it ends.
Google Cloud locks the retention of a log bucket, and Azure locks a time-based retention policy on a storage container, or the default policy of version-level immutability on the account; S3 Object Lock in compliance mode is the AWS equivalent.
On Azure either route, the account's version-level immutability policy or a container's time-based policy, must allow protected append writes, since Azure Monitor writes its logs as append blobs.
Choose the period with care: once locked, it cannot be shortened, and the stored logs are paid for until it ends.
On Google Cloud a locked bucket's retention cannot be extended either; on Azure and AWS a period set too short can still be extended.
