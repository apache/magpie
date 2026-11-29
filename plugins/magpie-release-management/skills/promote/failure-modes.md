<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-promote — failure modes

Load the file for the case that fired:

- Not vote-passed: rerun `release-vote-tally`, or confirm the vote result manually on the planning issue; there is no override (Golden rule 3).
- Target URL exists: [`blockers/target-exists.md`](blockers/target-exists.md).
- Trusted-hardware attestation missing: [`blockers/trusted-hardware.md`](blockers/trusted-hardware.md).
- A config key missing (`release_dist_backend`, `release_dist_url_template`, or `release_publish_command_template` for `self-hosted`): add it to `<project-config>/release-management-config.md`;
  see [`backends/self-hosted.md`](backends/self-hosted.md).
- Non-PMC RM: [`outcomes/handoff-non-pmc.md`](outcomes/handoff-non-pmc.md).
- A convenience artefact held: [`convenience-artefacts.md`](convenience-artefacts.md).

A render refused:

A render that cannot be emitted as configured — a `blocked` or mismatched Step 0 verdict, `self-hosted` without its template or with a held artefact staged alongside the source, an S3 bucket it cannot read, `github-releases` without `--draft-tag` or with an unconfirmed discrepancy, `atr` (not supported yet; ATR's Finish step promotes), an unknown backend —
exits `2` with `{"ok": false, "refused": "<why>"}`. Surface `refused` as written and stop; never compose the block by hand.
