<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# A project `[VOTE]` template (`canned_body`)

When `<project-config>/canned-responses.md` has a `[VOTE]` template block, save it to a file and pass it as `--canned-body`.
The render substitutes the metadata placeholders (`<vote_list>`, `<product-name>`, `<version>`, `<version>-rcN`, `<staging_url>`, `<svn_revision>`, `<tag_url>`, `<changelog_url>`, `<keys_url>`, `<vote_window_hours>`, `<swhid>`, `<atr_candidate_url>`, `<nexus_staging_url>`, `<planning_issue>`, `<RM name>`)
and appends the `[EXPEDITED]` / `[SKIP-VERIFY]` notices when those overrides are in force.
`<nexus_staging_url>` is set only when the RC has a Nexus staging repository (JVM artefacts); a canned block that carries it on a project without one is refused as a leftover placeholder.

Under `vote_backend = atr` the same template also receives the ATR links and vote-mode instructions, through either Magpie or ATR spellings:

| Magpie placeholder | ATR template variable | Value |
|---|---|---|
| `<atr_vote_url>` | `{{REVIEW_URL}}` | `https://<host>/vote/<atr_project>/<version>` |
| `<atr_manifest_url>` | `{{MANIFEST_URL}}` | `https://<host>/manifest/<atr_project>/<version>/<revision>` |
| `<atr_vote_instructions>` | `{{VOTE_INSTRUCTIONS}}` | the instructions for the ATR vote mode (`email` replies or `trusted` / voting in ATR) |
| `<atr_candidate_url>` | — | the same vote page link (unless `--atr-candidate-url` overrides it) |

`{{PROJECT_KEY}}`, `{{PROJECT_NAME}}`, `{{VERSION}}`, `{{REVISION}}`, `{{KEYS_FILE}}`, `{{TAG}}` and `{{DURATION}}` are filled too.
The render refuses the body when any `<...>` placeholder or `{{...}}` ATR variable is left after substitution, because `atr vote start --body-file` sends the text verbatim; fill it or remove it before rendering.
The body written for `--body-file` is `atr_vote_body`: the rendered body without the `To:` / `Subject:` header block.

For a podling the render fills `<vote_list>` with the selected electorate's address.
Use `To: <vote_list>` or omit the header and let the render add it.
A conflicting address or a copy to another list stops the render.

A project that ships JVM artefacts and has a Nexus staging repository should carry `<nexus_staging_url>` in its `[VOTE]` block.
The render substitutes the URL only where the placeholder already is, and adds a `warnings` entry when it is missing, because the body would otherwise name no staging repository.

The *How to verify* section is part of every `[VOTE]`, whichever backend sends it and whether the body came from the default template or from `canned_body`:
a PMC member reading the thread on their phone must find the agentic one-liner, the human-readable page, and the reproducibility record without opening the tracker.
When `canned_body` lacks the section, append it and tell the RM the project's canned block should gain it.
The *Agentic path* paragraph is fixed text describing what `verify-rc` does.
Keep it verbatim, including the SWHID and convenience-artefact clauses, even when the planning issue recorded no SWHID or the project declares no convenience artefacts;
only the *Reproducibility record* lines and the *Convenience artefacts* block vary with what the report provides.

The render does the appending: `verify_section_appended: true` and a `warnings` entry mean it added the section; pass the warning on to the RM.

When `canned_body` already has the section, the render keeps the project's text and adds nothing, so that section must itself carry the mandatory items.
It always warns that the generated section was not added, and lists in `canned_verify_missing` (one `warnings` entry each) every mandatory item it does not find:
this RC's SWHID (via `<swhid>`; a SWHID line when the planning issue recorded none), the ATR candidate page under `vote_backend = atr` (via `<atr_candidate_url>`),
and the `--trusted-hardware` reminder under `signing_mode = ci-automated`.
Pass each warning on to the RM; the project's canned block should gain what is missing.

## What every body carries

Every body, from the default template or from `canned_body`, carries the *How to verify this candidate* section: the reproducibility-record lines the planning issue provides, the fixed *Agentic path* paragraph with `/<verification_skill> <version>-rcN`,
the *Manual path* links, and the voter-obligation sentence.
The conditional blocks follow the facts: the SVN revision under `svnpubsub`, the ATR download link of every artefact, signature and digest under `release_dist_backend = atr`, the convenience artefacts when the project declares any,
the Nexus staging-repository URL when the RC carries JVM artefacts (Step 2 says where `--nexus-staging-repo` comes from),
the ATR vote page and file-manifest links under `vote_backend = atr` (derived from `atr_platform_url`, `atr_project`, the version and `--atr-revision`; `--atr-candidate-url` overrides only the candidate link in the verify section),
the CI-signed paragraph under `signing_mode: ci-automated`, and the `[EXPEDITED]` / `[SKIP-VERIFY]` notices
([`overrides/expedited.md`](overrides/expedited.md), [`overrides/skip-verify.md`](overrides/skip-verify.md)).
