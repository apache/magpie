<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# PyPI publish draft recipes

Each section is one workflow draft for the trusted-publishing gaps (H-RL-08 to H-RL-13).
`repo-hardening-apply-publish` fills the named template from `templates/publish/` with the project's inputs and writes it to the target;
`{name}` in a target is the workflow name (`pypi` unless given).
The two workflows work as a pair: neither passes the measures alone.
Magpie writes drafts only; it registers no trusted publisher and changes no setting.

## start: Start workflow on the default branch

Target: .github/workflows/start-{name}-publish.yml
Template: pypi/start-publish.yml
Measures: H-RL-09 H-RL-10

Runs on the default branch only, checks that the tag is a release tag, signed under that name by a key in the KEYS file and on the default branch, then starts the upload workflow on the tag with its own run id.
A release manager runs it from the Actions tab, first with `dry_run` on.

## publish: Upload workflow on the tag

Target: .github/workflows/publish-{name}.yml
Template: pypi/publish.yml
Measures: H-RL-01 H-RL-03 H-RL-08 H-RL-11 H-RL-12 H-RL-13 H-MN-03

Builds from the tag in a job with no registry identity, after checking that the start workflow on the default branch started it.
A final release is compared byte for byte with the voted files, whose signatures and checksums are checked first, and the voted files are uploaded; a release candidate is built once and uploaded under its candidate version.
The upload job alone has `id-token: write`, runs in the protected environment, refuses an approval by whoever started the publish, and attests the build provenance and the SBOM.
The result goes to the `RELEASE_WEBHOOK_URL` secret, an incoming webhook of the project's release channel; without the secret the run warns and posts nothing.
