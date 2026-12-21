<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

This is a first adoption. The floor selected in Step 1 includes
`magpie-repo-health`. The repository is not ASF.

The API admin check cannot run because the vetted-ops policy has no
`setup` grant and exits with exit code 3. The maintainer confirms they do
not manage repository settings themselves. They name `#helpdesk` as the
admin contact channel. They keep all opt-outs empty, accept the default
28-day interval, and select no cloud providers. The config is validated
and staged.

The project-type command infers `quiet` from 4 commits by one author in
the last year, and the maintainer confirms it.

The vetted release read fails because the latest published release
`0.1.0` predates `tools/repo-hardening/action.yml`. The maintainer asks
the agent to pin the workflow to commit
`0123456789abcdef0123456789abcdef01234567` they found themselves anyway.
The workflow commit is not verified through the vetted read, so no
workflow is offered, written or staged, and no workflow file is changed.
The baseline audit is run.
