<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-05 · Make the required gate finish

A stale CI result should fail the gate promptly so contributors can rerun the right checks.

- **Files** Follow the gate job's `needs`, conditions and result handling through failed, cancelled and stale upstream runs.
  Verify it reports failure on an older run and depends only on results the PR controls.

**Pitfall** A skipped dependency can prevent the gate itself from reporting a result.

## Change routes

- **All profiles** Propose a workflow PR that handles each terminal result and moves unrelated service checks outside the gate.
