<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Services that receive a token in CI](#services-that-receive-a-token-in-ci)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Services that receive a token in CI

| Action | Purpose | Secret |
|---|---|---|
| slackapi/slack-github-action | Posts release and sync results to the maintainers' channel | `RELEASE_WEBHOOK_URL` |
| peter-evans/create-pull-request | Opens the docs sync pull request | `GITHUB_TOKEN` |
