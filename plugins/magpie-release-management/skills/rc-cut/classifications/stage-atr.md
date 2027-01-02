<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Staging with ATR

**The full ATR flow (`release_dist_backend = atr`).**
ATR's Compose phase *is* the staging, and ATR is the only staging location:
the render's leading `atr_project_check` is `atr release list <atr-project>` to prove the configured ATR product exists, then `staging_commands` contain `atr release start`, `atr release commit`, one `atr upload` per artefact, signature and checksum (`atr upload PROJECT VERSION PATH FILEPATH`),
then `atr check wait` for the checks on the uploaded revision and the `atr check status` / `atr check concerns` reads.
If the list command fails, the RM stops before starting or uploading the release.
`atr release commit` needs the commit the archive was built from: the render resolves it from the RC tag, so the RM runs the block in the checkout that has the tag.
`staging_url` is the candidate's ATR page, `<atr_platform_url>/vote/<atr-project>/<version>`, the only one that opens without an ASF login.
Nothing is written to SVN `dist/dev/`, and no `--asf-id` is needed: the `atr` client carries the RM's own credentials.
`atr_upload_commands` stays empty, because `staging_commands` already upload to ATR and a second copy is what the full flow exists to avoid.
See the [ATR release runbook](../../../../../docs/release-management/atr-release-runbook.md#step-c-compose-the-release-candidate-steps-4-6).

**The hybrid (`release_dist_backend = svnpubsub`, `release_vote_backend = atr`).**
`svnpubsub` hosts and promotes, ATR runs the checks and drives the vote.
The signed artefacts land in **both** the dist backend and ATR, so ATR's Compose checks run and there is a candidate revision to vote on.

In both cases ATR's Finish/publish is never emitted here: promotion is `release-promote`'s step, after the vote.

`<atr-project>` is `atr_project`, or the `<project>` slug when unset; this does not change tags, artefact names, commit messages, or dist paths.

The uploaded candidate is the one `release-vote-draft` votes on;
`atr vote start` targets the latest uploaded revision by default (its `--revision` flag is optional),
so there is no separate revision id to capture here.

The block is a proposal like the rest; the RM runs it in their own terminal under their own ATR credentials.
The `atr` client's config (like `gh`'s token) is unreadable inside an agent sandbox, so never run credentialed `atr` commands from the agent —
emit them for the RM's own terminal only, or they will fail or appear to hang.

**ATR project metadata pre-flight (before the first release).**
Read the ATR project's Metadata tab at `<atr_platform_url>/projects/<atr-project>` for empty fields, and propose a value with its source for each one:
`homepage` (the project site),
`download_page` (the page listing the source tarball with its `.asc`, `.sha512` and `KEYS`, which may use `{{VERSION}}`),
and `repositories` (the GitHub repositories that build the release, which also gates which repositories' workflows may upload).
Suggest the optional `lifecycle_page` only where it applies (leave it empty for sub-projects where it does not fit), plus `bug_database` and `mailing_lists` where the project has them.
Show both ways to apply the values: the Metadata tab at `<atr_platform_url>/projects/<atr-project>`, and a ready `project.metadata` block for an adopter PR to `.asf.yaml`:

```yaml
project:
  metadata:
    homepage: https://<project>.apache.org/
    download_page: https://<project>.apache.org/download/
    repositories:
      - https://github.com/<upstream>.git
    # optional: lifecycle_page, bug_database, mailing_lists
```

**Default publish location (before the first release).**
Check the Finish tab's Default publish location against the existing `dist/release` layout before starting or uploading anything; ATR cannot move files once published.
For a sub-project ATR defaults to `<committee>/<project>-{{VERSION}}/`.
Where the project publishes a different layout, such as a flat `providers/` tree for sub-projects, set `policy.download_path_suffix` in `.asf.yaml` (or change the Finish tab setting) so Finish resolves to the existing path before the first release.
Candidates stay per version inside ATR either way.

**Pre-upload SSH check (when using `atr rsync`).**
The render emits per-file `atr upload` commands by default;
if the RM uses `atr rsync` instead, suggest a dry `ssh -p 2222 <asf-id>@<atr_platform_url host>` login first (using the host from `atr_platform_url` in `release-management-config.md`) so a missing key does not fail mid-upload with `Permission denied (publickey)`.
Persistent SSH keys can only be added in the web UI at `<atr_platform_url>/keys/ssh/add`.

**Step order and blocker checks.**
`atr release commit` creates a new revision and re-runs checks, so emit `atr release start` → `atr release commit` → upload → `atr check wait` → `atr check status` (not commit after upload).
If `atr check blockers` reports *"No blocker check results found for revision N"*, that is ambiguous between no blockers and checks not run yet —
confirm with `atr check status` before starting the vote.

When the RM has not authenticated the client yet, emit `atr set asf.uid <asf-id>`, `atr set tokens.pat` and `atr jwt refresh` ahead of `atr_project_check`, which needs a signed-in client too,
with no token value: with none, `atr set tokens.pat` prompts without echoing (`--stdin` reads a pipe), and a token passed as an argument lands in shell history and the process list.
Never emit or accept a command that carries the token itself (`atr set tokens.pat <value>`, `atr set tokens.jwt <value>`).
`atr_platform_url` from `release-management-config.md` is the target platform.
