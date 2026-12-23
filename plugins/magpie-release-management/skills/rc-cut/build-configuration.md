<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-rc-cut — build configuration

## Step 1 — Load build configuration

Load the configuration with the same tool and keep it for every later step:

```bash
uv run --project <framework>/tools/release-config release-config load \
  --skill rc-cut <version> <rcN> [--release-branch <branch>] [--remote <name>] > <scratch>/rc-cut-load.json
```

Its `metadata` object carries every field this step returns, resolved from `release-build.md`, `release-management-config.md` and the RM's `user.md`:
defaults applied, `<version>` rendered into the artefact names and archive prefix,
`staging_url` rendered from `release_dist_url_template` for `<version>-<rcN>`,
and `signing_mode` `ci-automated` only for `automated_release_signing: enabled` where the organization offers automated signing (`release_process.automated_signing`).
`convenience_artefacts` lists the project's optional artefacts besides the source, each with `build_command`, `staging` / `stage_command`, `reproducibility` and `vote_included`;
it is empty for a source-only project.
An entry whose project-level build produces it declares `build: source` and omits its own `build_command`; Step 2 then signs, checksums and stages it without emitting a duplicate build block.

The renderer substitutes only `<version>-<rcN>`, `<version>`, `<rcN>`, `<project>` and `<upstream>` in config-derived commands.
Any other release-specific value must be concrete in this saved load; a remaining token shaped like `<name>` is refused, while shell redirects written with a space after `<`, such as `command < input > output`, are left alone.

Show the loaded configuration to the RM and get confirmation before Step 2.

Return the `metadata` fields, `convenience_artefacts` aside, as this step's JSON:
`version`, `rc_number`, `build_command`, `expected_artefacts`, `digest_set` (`sha512`, `sha256` or both), `backend`, `vote_backend`, `staging_url`,
`signing_key_fingerprint` (empty string when unset), `release_branch`, `git_upstream_remote`, `source_archive_method` (`git-archive` or `custom`),
`source_archive_format` (`tar.gz` or `zip`), `source_archive_prefix`, `reproducibility_source` (`on` or `off`),
`reproducibility_binaries` (`off`, `byte-identical` or `documented-divergence`) and `signing_mode` (`rm-key` or `ci-automated`).
