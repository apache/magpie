<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Publish drafts

Drafts trusted publishing from signed release tags for the H-RL-08 to H-RL-13 gaps in the audit summary:
a start workflow on the default branch, an upload workflow on the tag, and the environment and tag rulesets they rely on.
Magpie writes drafts only: it registers no trusted publisher, creates no environment, files no ticket and sends no request.

## Inputs

- **The summary:** `<scratch>/hardening-summary.json` from `repo-hardening-audit`, with at least one of H-RL-08 to H-RL-13 GAP.
- **From the release configuration:** `keys_file_url`; the voted files URL from `release_dist_url_template` and `project_dist_name` (release bucket, `{tag}` for the tag);
  the registry from the `convenience_artefacts[]` entry with `publish_channel: pypi`, and its `stage_command` as the build command.
  Never guess a build command: without a `stage_command`, ask for it.
- **From `repo_health.hardening.publish`** in `<project-config>`: `reviewers`, `release_tags`, `tag_regex`, `environment`, `release_managers_team`.
- **`admin_contact`** from the same block, for the `delegated` request.
- **The packages:** the PyPI projects the workflow uploads (the `convenience_artefacts[]` names), and the names of the secrets that hold the stored registry token, to retire later.

Ask in one message for what is still missing: the tag patterns and the tag regex, the environment name (default `<registry>-publish`), and the reviewers.

## The reviewers

The reviewers are the release managers who approve an upload: two to six GitHub logins.
The user gives them; Magpie never picks them on its own.
For an ASF project, when the mail archive is reachable (PonyMail), offer candidates first:
the senders of the `[VOTE]` and `[RESULT]` threads on the project's dev list over the last two years, each mapped to a GitHub login through the person record when it has one.
Show each candidate with the threads that name them and the login found (or "no login on record"), and keep only those the user confirms.
Offer to save the confirmed list as `repo_health.hardening.publish.reviewers`.

## Plan the drafts

```bash
uv run --project <framework>/tools/repo-hardening repo-hardening-apply-publish plan \
  --summary <scratch>/hardening-summary.json --repository <upstream> \
  --keys-url <keys_file_url> --build-command '<stage_command>' [--dist-dir <dir>] \
  --tag-regex '<tag_regex>' --release-tag '<pattern>'... [--voted-url '<url with {tag}>'] \
  --reviewer <login>... [--environment <name>] [--release-managers-team <slug>] \
  [--admin-contact '<admin_contact>'] [--package <name>]... [--token-secret <SECRET>]... \
  --drafts-dir <workspace>/hardening-publish \
  --out <scratch>/hardening-publish-plan.json
```

It writes under `<workspace>/hardening-publish/` the two workflows at their repository paths, and per profile:

- `asf`: `asf-yaml-fragment.yml`, the environment and the tag-update ruleset to merge into `.asf.yaml`, and `infra-ticket.md` for the release-managers team and the tag-creation ruleset, which names a team `.asf.yaml` must not carry (H-ASF-01);
- `self-admin`: `settings-steps.md`, the tag-update ruleset to plan through Step 7 (`--measure H-RL-08`) and the environment, team and tag-creation ruleset to make by hand;
- `delegated`: `admin-request.md`, one request to the repository admins;
- for every profile, `owner-steps.md` for the package owners (and `packages.txt` with `--package`): the publisher to register per package, the [registration script](scripts/configure_pypi_trusted_publishers.py) for many packages, and the retirement of the stored token after the first trusted upload, through `infra-token-ticket.md` (`asf`), `admin-token-request.md` (`delegated`) or by hand (`self-admin`);
- `paths.txt`, `commit-message.txt` and `pr-body.md`.

It exits `2` with `error` on an input it cannot use; show the error and ask for that input.
Without `--voted-url` the upload workflow compares nothing, and H-RL-13 stays a GAP unless the project, which does not vote on its artefacts, opts out of it.

## Show the plan and ask

Show both workflows in full, the settings draft for the profile, the plan's notes, and the steps that come before the first upload:
a dry run (`dry_run` on, the default) of an existing release tag, then the trusted-publisher registration for each package, then the settings, and only after the first trusted upload the removal of the stored registry token.
End with one question: commit these drafts on a branch for review?
On anything but a yes, stop; the repository is unchanged.

## Edit, commit and open the PR

On a yes, follow [vetted-git-publish.md](vetted-git-publish.md):

1. Branch: `git-worktree-add` at the refreshed base (a branch named `hardening-publish-<date>`).
2. Copy the two workflows to their paths in the worktree.
   Under `asf`, merge `asf-yaml-fragment.yml` into `.asf.yaml` by hand: its `environments` entry under `github:`, and its ruleset appended to `github.rulesets` when the key exists.
   Never drop or rename an existing ruleset: `.asf.yaml` deletes a managed ruleset whose name disappears.
3. Run `vetted-op-checks` on `<workspace>/hardening-publish/paths.txt`, then `git-stage` and `git-commit` with `commit-message.txt` plus the harness attribution paragraph.
4. Show `pr-body.md` as it will be sent, run [pre-pr-adversarial-review.md](pre-pr-adversarial-review.md), and open the pull request only on a yes, through `vetted-op-git`.

The INFRA tickets, the by-hand steps, the admin requests and the owner steps are drafts the user files, makes, sends or hands on; show each in full.

## The registration script

PyPI has no API for adding a trusted publisher, so `owner-steps.md` points a package owner at [`scripts/configure_pypi_trusted_publishers.py`](scripts/configure_pypi_trusted_publishers.py).
The owner runs it on their own machine with `uv run`: it opens each project's Publishing settings in a browser where they log in themselves, fills in the form, skips projects that already have the publisher, and stops at PyPI's daily limit with the `--start-from` argument that resumes.
The browser profile that holds the login is removed at the end of each run, unless the owner names a directory to keep it in with `--profile-dir`.
Never run it, and never offer to: it acts on the owner's PyPI account.

## After the merge

- Under `asf`, remind the user to watch the commits@ list for an `.asf.yaml` error mail.
- Run the dry run before any real upload, and have the package owners follow `owner-steps.md` before the first one.
- Only after the first trusted upload has worked, retire the stored token as `owner-steps.md` says.
- Suggest running `repo-hardening-audit` again with `--repo`: H-RL-08 and H-RL-11 read the environment and the rulesets back.
