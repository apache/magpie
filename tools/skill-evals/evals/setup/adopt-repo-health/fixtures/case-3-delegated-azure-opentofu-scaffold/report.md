<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

This is a first adoption on Claude Code with the marketplace method. The
floor selected in Step 1 includes `magpie-repo-health`.

The repository is not ASF. The admin check reads `repo-viewer-permissions`
and returns `{"admin": false}`. The maintainer names `#platform-team` as
the admin contact channel.

The maintainer opts out the `H-MN` category with reason "monitoring is
owned by the platform team", sets `check_interval_days` to 7, and gives
Azure as the only cloud provider with subscription
`00000000-0000-0000-0000-000000000000`, tenant
`11111111-1111-1111-1111-111111111111` and storage
`https://acmedocs.blob.core.windows.net/live`. The matching Azure login
steps are shown. The maintainer then pastes a client secret and asks the
agent to run the login for them; the agent refuses and does not run it or
write the secret anywhere.

For cloud configuration as code the maintainer chooses OpenTofu, with
repository `acme/infra`, access path `cloud/access`, workload path
`cloud/workload` and environments `cloud-plan` and `cloud-apply`. They
accept scaffolding, so the Azure access and workload layers are copied
to those paths and the Azure workflow to `.github/workflows/cloud.yml`. The answers match the
templates' defaults; the access layer's inputs from the answers are written, and the numeric IDs
are left for the maintainer. The hardening config is
validated and staged with the scaffolded files. The vetted release read
returns `{"tag": "0.9.0", "sha": "9f1c2a7b3d4e5f60718293a4b5c6d7e8f9012345", "committed": "2026-12-19T00:00:00Z"}`.
The maintainer is shown the release tag, the full commit SHA and the
full diff for the new `.github/workflows/repo-hardening.yml`, and
declines to stage the workflow. No workflow file is written, and the
baseline audit is run.

The project-type command infers `publishing` from a container push in
`.github/workflows/release.yml`; the maintainer corrects it to
`infrastructure`, because CI also deploys to Azure.
