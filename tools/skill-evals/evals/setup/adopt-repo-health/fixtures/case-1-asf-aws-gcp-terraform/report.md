<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

This is a first adoption on Claude Code with the marketplace method. The
floor selected in Step 1 includes `magpie-repo-health`.

The repository has an `apache/` origin remote and a root `.asf.yaml`. The
maintainer confirms this is an ASF project when asked to confirm the
profile, and names `INFRA Jira` as the admin contact channel.

For the hardening opt-out walk-through, the maintainer opts out the whole
`H-BR` category with reason "branch rules are managed centrally" and opts
out measure `H-DP-02` with reason "Dependabot is configured by the
organisation". No `until` dates are given.

The maintainer sets `check_interval_days` to 14. CI reaches AWS and Google
Cloud. For AWS they give account `123456789012`, SSO profile
`magpie-audit` and storage `s3://acme-docs-live`. For Google Cloud they
give project `example-project`, audit account
`magpie-audit@example-project.iam.gserviceaccount.com` and storage
`gs://example-docs-live`. The maintainer is shown the matching single
sign-on login commands to run in their own terminal.

For cloud configuration as code the maintainer chooses Terraform, with
repository `acme/infra`, access path `cloud/access`, workload path
`cloud/workload` and environments `cloud-plan` and `cloud-apply`. They
decline scaffolding the template files now. The hardening config is
written, passes the validator and is staged. The vetted release read
fails because the latest published release `0.1.0` predates
`tools/repo-hardening/action.yml`; no workflow is offered or staged and
no workflow file is changed. The baseline `repo-hardening-audit` run is
started and reports its counts.

The project-type command infers `infrastructure` from an AWS login in
`.github/workflows/deploy.yml`, suggesting the `advanced` target level, and
the maintainer confirms it. Asked how changes land, the maintainer says the
project works commit-then-review.
