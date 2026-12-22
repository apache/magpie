<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

This is a first adoption on Claude Code with the marketplace method. The
floor selected in Step 1 includes `magpie-repo-health`.

The repository is not ASF. The admin check reads `repo-viewer-permissions`
and returns `{"admin": true}`, so the maintainer administers it
themselves.

The maintainer opts out nothing, keeps the default check interval, and
gives Google Cloud as the only cloud provider with project
`acme-site-prod` and audit service account
`audit@acme-site-prod.iam.gserviceaccount.com`. The matching Google
Cloud login steps are shown.

The project-type command infers `infrastructure` from a Google Cloud
login in `.github/workflows/deploy.yml`, suggesting the `advanced` target
level, and the maintainer confirms it.

For cloud configuration as code the maintainer chooses Terraform, with
repository `acme/site`, access path `infra/gcp-access`, workload path
`infra/gcp-workload` and environments `infra-plan` and `infra-apply`,
none of them the templates' defaults. They accept scaffolding, so the
Google Cloud access and workload layers are copied to those paths and
the Google Cloud workflow to `.github/workflows/cloud.yml`. The
repository's numeric ID and its owner's numeric ID are not known in
this run. The hardening config is validated and staged with the
scaffolded files, and the baseline audit is run.
