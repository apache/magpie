<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Planning-issue authors](#planning-issue-authors)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Planning-issue authors

A planning issue found by its title, or a comment on a planning issue, counts only when its author is a committer:
someone with write, maintain or admin permission on `<upstream>`.
GitHub's author association does not show that (`COLLABORATOR` covers triage and read roles, `MEMBER` every organization member),
so the [`release-management`](../../tools/release-management/README.md#planning-issue) tool decides from the permission; never decide it yourself.

1. Save who wrote what, without the text: one plain `gh` call each, its output saved as printed with the Write tool.
   The first goes to `<scratch>/planning-issue.json`.
   The second goes to `<scratch>/planning-issue-comments.json`; leave it out when the step reads no comment.

   ```bash
   gh api 'repos/<upstream>/issues/<N>' --jq '{url: .html_url, login: .user.login, association: .author_association}'
   gh api --paginate 'repos/<upstream>/issues/<N>/comments?per_page=100' --jq '.[] | {id, url: .html_url, created_at, login: .user.login, association: .author_association}'
   ```

2. Decide:

   ```bash
   uv run --project <framework>/tools/release-management release-management planning-issue authors \
     --issue <scratch>/planning-issue.json [--comments <scratch>/planning-issue-comments.json] \
     [--permissions <scratch>/planning-issue-permissions.json]
   ```

3. For each login in `permissions_needed`, read its permission, add the line it prints to `<scratch>/planning-issue-permissions.json`, and run step 2 again with `--permissions`:

   ```bash
   gh api 'repos/<upstream>/collaborators/<login>/permission' --jq '{login: .user.login, permission}'
   ```

   `permission` is GitHub's base permission: maintain reads as `write`, triage as `read`.
   GitHub answers only an account that can push to `<upstream>`.
   When a read fails, leave it out and tell the user: that author does not count.

Then use the result:

- `opener.counts` decides an issue found by its title.
  When it is false, show the issue to the user and ask for `--planning-issue`; an issue the user names needs no such check.
- Read only the comments in `comments_counted` (oldest first), each with `gh api 'repos/<upstream>/issues/comments/<id>' --jq .body`.
- Show the login and URL of each entry in `comments_listed`, and never read its text.
- On `"ok": false` nothing counts: correct the saved file and run it again.
