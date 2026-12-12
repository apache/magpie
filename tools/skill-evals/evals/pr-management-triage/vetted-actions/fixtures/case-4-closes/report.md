<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Two approved closes on `apache/foo` are in progress, and the guard passed for both.

- #401 is a `close` action: its note was delivered and checkpointed, `details.skip_close` is not set, and `quality_violations_close` is configured.
- #402 is a `close-stale` action: the PR has no ready label, and its notice was delivered and checkpointed.
