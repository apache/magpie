<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-06 · Review automated content syncs

Generated updates should arrive as bot PRs and merge automatically only after human approval.

- **Files** Trace the sync job's push destination, PR creation and auto-merge request.
- **GitHub API** Check `allow_auto_merge` in `repo-settings` together with required reviews and the bot's bypass rights.

**Pitfall** A bot that opens a PR can still push directly on a retry path.

## Change routes

- `self-admin` Propose a workflow PR and the auto-merge option through the API once review is enforced.
- `delegated` Pair the workflow PR with a draft admin request for auto-merge after required review.
- `asf` Propose the bot PR flow and `github.pull_requests.allow_auto_merge` in `.asf.yaml` with required review.
