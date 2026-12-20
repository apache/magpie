<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-promote — release metadata

## Step 1 — Load release metadata

Read from the planning issue (and git):

| Metadata field | Source | Key / location |
|---|---|---|
| `staging_url` | planning issue body | URL under `dist/dev/<project>/<version>-rcN/` (for `release_dist_backend = svnpubsub`, or backend-equivalent staging location) |
| `result_vote_url` | planning issue body or `--result-vote-url` | Archive URL of the `[RESULT] [VOTE]` thread; used in the `svn mv -m` message for `release_dist_backend = svnpubsub` |
| `rc_commit_sha` | git / planning issue body | commit the `<version>-rc<N>` tag points to; the final `<version>` tag is cut on this SAME commit (no rebuild). `git rev-list -n1 <version>-rc<N>` |
| `verify_rc_binaries` | planning issue body | the `release-verify-rc` Step 9 result for this RC: which convenience artefacts reproduced (`identical` / documented `WARN`) and which `differs` |

Then load the config-derived fields with the same tool, save them,
passing one `--verify-binary <name>=<identical|warn|differs>` per convenience artefact from `verify_rc_binaries`:

```bash
uv run --project <framework>/tools/release-config release-config load \
  --skill promote <version>-rc<N> [--verify-binary <name>=<status> …] > <scratch>/promote-load.json
```

Its `metadata` carries the config-derived fields Step 2 renders from, among them `staging_url`,
`target_url` (the template rendered with `<bucket>=release` and the `-rcN` suffix stripped),
`rm_gpg_fingerprint` (the RM's `user.md` `release_manager.gpg_fingerprint`, the key the final `<version>` tag is signed with),
and `convenience` — the artefacts split into `publish` and `held` for Step 2's reproducibility gate.
If the planning issue's `staging_url` differs from the loaded one, surface the discrepancy to the RM; do not pick one silently.

Surface the loaded metadata to the RM for a brief sanity check before proceeding to Step 2.
