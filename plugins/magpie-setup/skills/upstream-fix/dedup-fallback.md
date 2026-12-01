<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step 3 fallback — searching without a vetted route

Companion to [`SKILL.md`](SKILL.md). Read it in Step 3 when neither vetted search route exists.

Where neither route exists (no framework clone, one not yet listed in `operator-git.toml`, or a framework-clone policy whose approved copy is missing or stale, as it is right after a policy change merges: `--policy-from` acts only on an approved copy, so the read is refused), run `gh search issues --repo apache/magpie "<token>"` and `gh search prs --repo apache/magpie "<token>"` where `gh` has its credentials, without `--state` (it takes only `open` or `closed`, and `--state all` fails the call, so every quirk looks novel).
