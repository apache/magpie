<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-rc-cut — build configuration

## Step 1 — Load build configuration

If Step 0 resolved automatic component tags, use its saved `rc-cut-load.json` unchanged.
Otherwise load the configuration once for every later step:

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
    rc_number: auto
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

### Step 0 tag availability

**Automatic wave.** Set `rc_number: auto` on each component that needs discovery.
Use its own `<version>` and exactly one `<rcN>` in `rc_tag`.
The next number is one above the highest positive RC matching that component's full pattern.
For example, `providers-amazon/9.0.0rc2` and `providers-amazon/9.0.0rc10` give `rc11`.
Other versions and extra suffixes do not count. No matches means `rc1`.
An explicit number stays fixed.

1. When any component uses `auto`, run the load command above during Step 0, saving to
   `<scratch>/wave-input.json` instead. Get the list of reads with
   `uv run --project <framework>/tools/release-management release-management rc-cut resolve-tags --load <scratch>/wave-input.json`.
2. Use a fresh `<scratch>/wave-refs/` directory. For every `{prefix, file}` in `tag_reads`,
   run `~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller release-rc-cut tags <prefix>`
   and save the complete output under the given filename in that directory.
   Stop on a failed or incomplete read. Only a successful read with no matches gives an empty file.
3. Run the same `resolve-tags` command with `--refs-dir <scratch>/wave-refs` and save its output as
   `<scratch>/rc-cut-load.json`. Stop on a nonzero exit and surface `refused`.
   This checks the wave tag and fixed tags too. If a tag becomes occupied before the push,
   stop and repeat Step 0 with fresh reads and RM confirmation.

**Single product or all numbers fixed.** For a conventional release, check
`<version>-<rcN>`. For a wave, check the rendered `wave_tag` and every component `rc_tag`.
For each tag, read the upstream tags with
`~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller release-rc-cut tags <tag>`,
save what it printed to a separate `<scratch>/rc-tags-<N>.txt`, and decide with
`uv run --project <framework>/tools/release-management release-management rc-cut tag-exists --refs <scratch>/rc-tags-<N>.txt <tag>`.
The read lists every tag starting with the prefix (`rc1` also lists `rc10`).
The command matches exactly. If `rc_tag_exists` is `true`, block and report it.
If it is `null`, block and rerun the read.

### Step 1 confirmation

Show the loaded configuration to the RM and get confirmation before Step 2.

Return the `metadata` fields, `convenience_artefacts` aside, as this step's JSON:
`version`, `rc_number`, optional `wave_tag` and `release_components`, `build_command`, `expected_artefacts`, `digest_set` (`sha512`, `sha256` or both), `backend`, `vote_backend`, `staging_url`,
`signing_key_fingerprint` (empty string when unset), `release_branch`, `git_upstream_remote`, `source_archive_method` (`git-archive` or `custom`),
`source_archive_format` (`tar.gz` or `zip`), `source_archive_prefix`, `reproducibility_source` (`on` or `off`),
`reproducibility_binaries` (`off`, `byte-identical` or `documented-divergence`) and `signing_mode` (`rm-key` or `ci-automated`).
