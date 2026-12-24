<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-rc-cut — build configuration

## Step 1 — Load build configuration

Load the configuration with the same tool and keep it for every later step:

```bash
uv run --project <framework>/tools/release-config release-config load \
  --skill rc-cut <version> [<rcN>] [--release-branch <branch>] [--remote <name>] > <scratch>/rc-cut-load.json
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

For a multi-component wave, `release-build.md` additionally declares the
wave's source tag and one record per component. `<version>` in `wave_tag`
means the date-named wave identifier; inside a component `rc_tag`,
`<version>` and `<rcN>` mean that component's own values:

```yaml
# In the Source archive table:
wave_tag: providers/<version>

# In ## Release components:
release_components:
  - name: amazon
    version: 9.0.0
    rc_number: rc2
    rc_tag: providers-amazon/<version><rcN>
  - name: google
    version: 10.1.0
    rc_number: rc1
    rc_tag: providers-google/<version><rcN>
```

The release identifier remains the ATR version and dist folder. The source
archive is built from `wave_tag`; convenience artefacts retain their own
component versions. Both fields are optional as a pair, so existing
single-product configuration still produces only `<version>-<rcN>`.

**Tag-availability check.** For a conventional release, check
`<version>-<rcN>`. For a wave, check the rendered `wave_tag` and every
component `rc_tag`; this confirms each component's configured `rc_number` is
its next free RC number. For each tag, read the upstream tags with
`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller release-rc-cut tags <tag>`,
save what it printed to a separate `<scratch>/rc-tags-<N>.txt`, and decide with
`uv run --project <framework>/tools/release-management release-management rc-cut tag-exists --refs <scratch>/rc-tags-<N>.txt <tag>`.
The read lists every tag starting with the prefix (`rc1` also lists `rc10`);
the command matches exactly. If `rc_tag_exists` is `true`, block and report it.
If it is `null`, the saved read holds something other than `refs/tags/` lines
(an error, a truncated save): block and rerun the read.

Show the loaded configuration to the RM and get confirmation before Step 2.

Return the `metadata` fields, `convenience_artefacts` aside, as this step's JSON:
`version`, `rc_number`, optional `wave_tag` and `release_components`, `build_command`, `expected_artefacts`, `digest_set` (`sha512`, `sha256` or both), `backend`, `vote_backend`, `staging_url`,
`signing_key_fingerprint` (empty string when unset), `release_branch`, `git_upstream_remote`, `source_archive_method` (`git-archive` or `custom`),
`source_archive_format` (`tar.gz` or `zip`), `source_archive_prefix`, `reproducibility_source` (`on` or `off`),
`reproducibility_binaries` (`off`, `byte-identical` or `documented-divergence`) and `signing_mode` (`rm-key` or `ci-automated`).
