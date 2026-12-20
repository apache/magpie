<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Cloud drafts

Drafts the Terraform or OpenTofu changes for the H-CL gaps in the audit summary.
Magpie writes draft files only: never run `terraform` or `tofu plan` or `apply`, and never apply an access or workload layer yourself.

## Inputs

- **The summary:** `<scratch>/hardening-summary.json` from `repo-hardening-audit`.
- **The provider:** the configured provider whose H-CL measures are GAP, from `repo_health.hardening.cloud` in `<project-config>` (`aws`, `gcp` or `azure`).
- **The tool:** `cloud.iac.tool` from the same block (`terraform` or `opentofu`), default `opentofu`.
- **The paths:** `cloud.iac.access_path` and `cloud.iac.workload_path` when configured, default `cloud/access` and `cloud/workload`.

## Plan the drafts

From the infrastructure repository checkout, nothing in the repository is changed yet:

```bash
uv run --project <framework>/tools/repo-hardening repo-hardening-apply-cloud plan \
  --summary <scratch>/hardening-summary.json --provider <aws|gcp|azure> --tool <terraform|opentofu> \
  --drafts-dir <workspace>/hardening-cloud [--access-path <access_path>] [--workload-path <workload_path>] \
  [--measure <ID>]... --out <scratch>/hardening-cloud-plan.json
```

The command writes the drafts under `<workspace>/hardening-cloud/` with the repository-relative targets, plus:

- `paths.txt`, the changed files for `vetted-op-checks` and `git-stage`;
- `commit-message.txt`, the draft commit message;
- `pr-body.md`, the draft pull request body with every draft in apply order.

It exits `1` with `error` on an input the command cannot use, including an unsafe path or a missing H-CL recipe.
No `plan` or `apply` command is run.

## Show the plan and ask

Show every draft file and its diff, the notes for each measure, and the apply order from the JSON plan.
Access layer drafts come first and the workload layer follows; every H-CL-06 or H-CL-09 gap carries drafts for both layers.
State the order explicitly: an administrator applies the access layer through single sign-on after review, then the workflow change, then the reviewed plan-and-apply workflow applies the workload layer.
End with one question: commit these cloud drafts on a branch for review?
On anything but a yes, stop; the repository is unchanged.

## Edit, commit and open the PR

On a yes, follow [vetted-git-publish.md](vetted-git-publish.md) in the repository that holds the cloud code:

1. Branch: `git-worktree-add` at the refreshed base (a branch named `hardening-cloud-<provider>-<date>`).
2. Copy the approved draft files from `<workspace>/hardening-cloud/<target>` to the matching worktree paths and run `vetted-op-checks` on `<workspace>/hardening-cloud/paths.txt`.
3. `git-stage` the paths and `git-commit` with the message from `commit-message.txt`, after adding the harness attribution paragraph.
4. Generate the lock files for each layer with the selected tool for the CI and maintainer platforms (`terraform providers lock` or `tofu providers lock`, and `terraform init -backend=false -lockfile=readonly` or `tofu init -backend=false -lockfile=readonly` to check them), or leave the lock-file regeneration for the maintainer when the tool is not installed; never commit without the lock-file note.
5. Show `pr_title` and `pr-body.md` as they will be sent, run [pre-pr-adversarial-review.md](pre-pr-adversarial-review.md), and open the pull request only on a yes, through `vetted-op-git`.

## After the merge

- Tell the user the access layer drafts must be applied by the administrator through single sign-on before the workflow that relies on them is merged or run.
- The workload layer drafts and any workflow draft are applied by the reviewed plan-and-apply workflow after its approval environments are in place; Magpie applies neither.
- Suggest running `repo-hardening-audit` again after the cloud changes land.
