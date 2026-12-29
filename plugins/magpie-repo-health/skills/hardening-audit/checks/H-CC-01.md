<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CC-01 · Give reporters a private contact

Reporters need a private address and a realistic expectation of when they will hear back.

## Why it matters

**What it is.** A `SECURITY.md` file that names a private address for vulnerability reports and when reporters can expect an answer.

**What it protects.** Vulnerabilities in your project, from becoming public before there is a fix.

**If you skip it.** A finder with nowhere private to go opens a public issue, and the vulnerability is public before there is a fix.
A report that sits unanswered is often published by the finder after a waiting period, again before a fix.

**Before you turn it on.** Promise only response times the team can keep, and check that the address reaches more than one person who reads it.
Remove links that send reporters to public issues instead.
The change is a pull request.
<!-- asf-only -->
Under the ASF profile, reports go to the project's private security list and the ASF security team, and `SECURITY.md` points there.
<!-- /asf-only -->

## How it is checked

- **Files** Read the effective `SECURITY.md` in `.github/`, the root or `docs/` for the reporting address and response times.
- **Inherited files** When the checkout has no `SECURITY.md`, read the organization's default from its `.github` repository (root, `.github/` or `docs/`) and judge its content the same way.
  Report where the file came from (`inherited from <org>/.github`).
  If that read fails or the organization's `.github` repository is not readable, report UNKNOWN with what to confirm, not GAP.

**Pitfall** A public issue link can divert reports away from a private channel documented only in a second copy.

## Change routes

- **All profiles** Propose a policy PR naming the monitored private address and expected acknowledgement and follow-up times.
  When the organization's inherited `SECURITY.md` is accepted as it is, record an opt-out for H-CC-01 with the reason in `repo-health-config.md` instead of adding a duplicate file.
