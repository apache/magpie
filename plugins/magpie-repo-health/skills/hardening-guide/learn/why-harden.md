<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Why harden a repository

Your users install what your repository builds, so anyone who can change what it builds can reach them.
Attackers know this: taking over one popular project is cheaper than attacking its users one by one.
Hardening closes the routes they use, most of them with a setting or a few lines of workflow.

## What attackers do

A few routes account for most of the real incidents.

**Changing the code without review.**
Whoever can push to the default branch, or move a release tag, decides what the next release contains.
In 2021 two malicious commits were pushed to the PHP source repository under the names of two core developers, after the project's own git server was compromised
([announcement](https://news-web.php.net/php.internals/113838)).
On a hosted forge such as GitHub the matching route is a stolen maintainer token, and branch and tag rules that only an approved pull request can satisfy stop it; see the branches page.
Part of the problem was that unsigned commits could carry real developers' names with nothing to show they were not theirs;
requiring signed commits makes such forged authorship easier to spot, though signing alone would not have stopped the push.

**Stealing secrets from CI.**
A workflow holds the tokens that publish packages, push images and reach cloud accounts.
In March 2025 the tags of the widely used `tj-actions/changed-files` action were moved to a malicious commit that printed the secrets of every workflow using it into the run logs
([GitHub advisory](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3)).
In 2021 Codecov's uploader script was altered for about two months to send the CI environment, with its credentials, to an attacker's server
([Codecov](https://about.codecov.io/security-update/)).
Pinning actions and downloads, giving each job only the permissions it needs, and keeping secrets out of jobs that do not use them are the defence.

**Running an outsider's code with the project's privileges.**
A pull request from a fork is code from anyone.
In 2025 an attacker used a `pull_request_target` workflow of the Nx build system, which put pull request text into a shell script, to obtain the npm publishing token and publish packages that stole their users' credentials
([GitHub advisory](https://github.com/advisories/GHSA-cxm3-wv7p-598c)).
In 2024 an attacker who had got into the GitHub Actions workflows of the Ultralytics Python package poisoned the Actions cache its build used, and the release workflow published malicious versions through the project's own trusted publishing setup
([PyPI analysis](https://blog.pypi.org/posts/2024-12-11-ultralytics-attack-analysis/)).
Pull request jobs without secrets, no `pull_request_target`, and release jobs that restore no cache are the defence.

**Publishing something the repository never built.**
A long-lived registry token works from anywhere, so whoever holds it can publish.
In the Ultralytics case, later malicious releases were uploaded with an old API token that was still valid, and had no matching activity in the repository.
In 2025 the Shai-Hulud worm spread through npm by stealing maintainers' tokens and publishing infected versions of their packages
([GitHub](https://github.blog/security/supply-chain-security/our-plan-for-a-more-secure-npm-supply-chain/)).
In 2024 the xz backdoor was in the release tarballs but partly absent from the git repository, so reviewing the git repository alone did not reveal it
([report](https://www.openwall.com/lists/oss-security/2024/03/29/4)).
Trusted publishing, provenance and building releases only from reviewed tags are the defence.

## What hardening does not do

It does not find bugs in your code, and it does not stop a trusted maintainer who decides to do harm.
It makes each of the routes above need more than one mistake, and it makes what happened visible afterwards.

## Where to start

The measures are ranked into priority levels, from `critical` (every repository, now) to `exemplary` (nice to have),
by whether the attack has been used against real projects, what an attacker gains, and what the measure costs.
Your project type suggests how far down the list to go.
[Hardening levels](../../../../../docs/repo-health/hardening-levels.md) explains both.

Turning a measure on has costs too: a bot that pushed directly needs a pull request, a release needs an approval click, a workflow needs a new permission line.
The guide names those costs before each change, so nothing breaks by surprise.
