<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-vote-draft — RC metadata

## Step 1 — Load RC metadata

Load the config-derived fields with the
[`release-config`](../../../../tools/release-config/README.md) tool and keep them for Steps 2 and 3:

```bash
uv run --project <framework>/tools/release-config release-config load \
  --skill vote-draft <version>-rcN > <scratch>/vote-draft-load.json
```

Its `metadata` carries the config-derived fields the renders read, among them `vote_window_hours`, `vote_backend` (`manual` default, or `atr`), `atr_platform_url` under `atr`,
`verification_doc_url` and `reproducibility_doc_url` (rendered at `<version>-<rcN>`, so voters read the tree under vote), `nexus_staging_repo` (when the project declares one) and the rendered `staging_url`.

Read the rest from the planning issue body and the project files; never invent a value (Hard rules).
Where a field comes from a planning-issue comment, read only comments by a committer (decided by the [committer check](../../planning-issue-authors.md); list, never read, one by anyone else):

| Field | Source | Render flag |
|---|---|---|
| `product_name` | `<product-name>`: `release-management-config.md` → `product_name`, else `<PROJECT>` | `--product-name` |
| `staging_url` | planning issue body, under `dist/dev/<project>/<version>-<rcN>/` for `release_dist_backend = svnpubsub`, the candidate's ATR page for `atr` (default: the loaded one) | `--staging-url` |
| `svn_revision` | `svn info --show-item last-changed-revision <staging_url>` (or `svn log -l1`): **required** when `release_dist_backend = svnpubsub`, since SVN branches are mutable and this pins exactly which artefacts voters reviewed | `--svn-revision` |
| `tag_url`, `changelog_url` | planning issue body | `--tag-url`, `--changelog-url` |
| `repro_record` | the most recent `release-rc-cut` comment for this RC by a committer (see [`reproducibility.md`](../../../../docs/release-management/reproducibility.md)); save it to a file | `--rc-comment`, or `--repository` / `--commit` / `--swhid` / `--epoch` / `--sha512` for a record kept elsewhere |
| `canned_body` | `<project-config>/canned-responses.md` `[VOTE]` template block, if present | `--canned-body` |
| `atr_revision`, `atr_vote_mode` | required when `vote_backend = atr`: the ATR revision under vote from the planning issue (or `atr revisions`), and the ATR project policy's `policy_vote_mode` (`email` or `trusted`, from the project's Vote tab or `GET /api/policy/get/<atr_project>`); never guess either | `--atr-revision`, `--atr-vote-mode` |
| `atr_candidate_url` | optional override of the derived ATR vote page link in the verify section; the render derives `https://<host>/vote/<atr_project>/<version>` and `https://<host>/manifest/<atr_project>/<version>/<revision>` from `atr_platform_url`, `atr_project`, `<version>` and `--atr-revision` | `--atr-candidate-url` |
| `nexus_staging_repo` | a `nexus-staging-repo:` line or staging-repository URL on the planning issue for this RC, then (last resort) `release-build.md § JVM artefact checks` → `nexus_staging_repo`; the id changes with every RC, so a stored value may name the previous one (JVM artefacts only: the id is never guessed) | `--nexus-staging-repo` |

When the planning issue has no reproducibility record by a committer, say so: the render leaves out the lines it lacks.
Surface the loaded metadata to the RM for confirmation before Step 2.

For an ASF podling (`values.podling: true` at preflight), draft separate manual votes on the same RC.
Use `--electorate ppmc` for `vote_dev_list` and `--electorate ipmc` for `general@incubator.apache.org` in Steps 2 and 3.
Keep the same artefacts and revision, but separate threads, send times and confirmations.
The [votes](https://incubator.apache.org/guides/releasemanagement.html#podling_constraints) may run in either order or in parallel.
Both must pass. Never fall back to one vote or ATR.
Omit `--electorate` for other projects.
