<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Rust SBOM pipeline](#rust-sbom-pipeline)
  - [Prerequisites](#prerequisites)
  - [Detect Cargo artifacts](#detect-cargo-artifacts)
  - [Configuration](#configuration)
  - [Operations](#operations)
    - [Generate one SBOM per artifact](#generate-one-sbom-per-artifact)
    - [Embed a Rust library](#embed-a-rust-library)
    - [Publish](#publish)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Rust SBOM pipeline

**Capability:** contract:sbom-pipeline

**Kind:** implementation

**Vendor:** Rust

A crate and an executable built from it can have the same dependencies but ship different content.
The [SBOM pipeline contract](../sbom-pipeline/) gives each its own SBOM.
This adapter uses [`cargo-cyclonedx` 0.5.10](https://github.com/CycloneDX/cyclonedx-rust-cargo/blob/cargo-cyclonedx-0.5.10/cargo-cyclonedx/README.md),
checked with Cargo 1.94.0 on a package with a binary and a `cdylib`.
Keep the project's existing generator if it supplies the data below.
The [shared operations](../sbom-pipeline/README.md#operations) that complete and validate the reports are planned.

## Prerequisites

- **Runtime:** The project's Rust toolchain and build targets.
- **CLIs:** Cargo and the selected generator. For this example, install it with `cargo install cargo-cyclonedx --version 0.5.10 --locked`.
- **Credentials / auth:** The build's credentials for private dependencies and publication.
- **Network:** Cargo fetches dependencies from the configured registries and Git repositories unless cached or vendored.

## Detect Cargo artifacts

`detect(checkout)` finds `Cargo.toml` and runs `cargo metadata --format-version 1 --no-deps`.
Follow `workspace_members` to each package's manifest, version, `publish` setting and targets.
Check the release jobs to see which members go to a registry and which executables or libraries go to a download area.
A member with `publish = false` can still produce a distributed binary.
Match `compiler-artifact` records from `cargo build --message-format=json` to the files actually shipped.

## Configuration

`configure(artifact)` adds the generator to the build job that produces the artifact.
Use the [project's configured supplier](../sbom-pipeline/README.md#configuration).
The Rust adapter adds no configuration keys.
Use the same lockfile and feature selection as the build.
For a package that ships a crate and native binaries, add these commands to the build script,
with `SOURCE_DATE_EPOCH` set by the project and `target` set to the release target.

```bash
target=aarch64-apple-darwin
cargo build --locked --release --target "$target"
cargo cyclonedx --format json --spec-version 1.7 --no-build-deps \
  --describe crate --target "$target"
cargo cyclonedx --format json --spec-version 1.7 --no-build-deps \
  --describe binaries --target "$target"
```

The generator writes reports beside the member manifests.
Stage each run's reports outside the package before changing targets or features so the next run cannot overwrite them.
For a crate supporting multiple platforms, also inspect `--target all` and the published manifest for conditional dependencies.
For each binary, use its own target triple and feature set.

## Operations

### Generate one SBOM per artifact

`generate(artifact)` matches each report to its package and build output.
For example, `sample-format.cdx.json` describes the crate and `sample-format_bin.cdx.json` describes the executable.
Use `pkg:cargo/sample-format@1.2.0` for the crate.
Distinguish a downloadable binary with a qualifier such as
`pkg:cargo/sample-format@1.2.0?file_name=sample-format-aarch64-apple-darwin`.

Inspect the packaged files and the link inputs.
If the crate declares `itoa` and ships only its own sources, record the `itoa` requirement as external.
If the binary contains the linked `itoa` code, record `itoa` as embedded.
Check native libraries that a build script links or copies into the artifact separately.

| Contract rule | Output from the example | Work to finish the SBOM |
|---|---|---|
| 1. Format and granularity | Native CycloneDX 1.7 JSON with the explicit flags above. Crate mode lists Cargo targets under the subject. | `generate` keeps one report per shipped artifact and removes target entries that represent build outputs absent from the artifact. |
| 2. Subject | Type, name, version, license expression when declared, and a Cargo purl that may contain a local `download_url` or source path. | `generate` checks the type, builds a stable artifact purl, resolves any `license-file` to an SPDX expression and records the `build` lifecycle. `normalize` fills the configured supplier. |
| 3. Components | Dependency edges, Cargo package IDs as refs, registry purls, declared licenses and available checksums. | `generate` checks hashes and licenses, removes build and test inputs and retains only shipped or runtime dependencies. `normalize` drops excluded components, derives refs from purls or `name@version` and rewrites every edge, including nested refs. |
| 4. Assemblies | A dependency graph without packaging information. | `generate` marks external requirements `isExternal: true` at the top level. `embed` adds bundled parts and their graphs. |
| 5. Reproducibility | Version `1` and a timestamp from `SOURCE_DATE_EPOCH`. The sample omitted `serialNumber` and had checkout paths in refs. | `normalize` removes local paths, derives a UUID v5 from the final subject purl, sets the epoch timestamp and sorts arrays. Compare the final bytes across clean builds. |
| 6. Distribution | Intermediate JSON files in the package directory. | `publish` includes the validated JSON in the crate or beside a download. |
| 7. Source releases | Cargo describes packages and targets. | Use the separate `generate-source` inventory for files under different terms, checked against `LICENSE` and `NOTICE`, with lifecycle `pre-build`. |

### Embed a Rust library

For a Python wheel shipping a Rust `cdylib`, use the `--describe binaries` report for the exact library copied into the wheel.
Check it against the linked crates and native libraries.
In `embed(wheel, library)`, make the library's subject a component of the wheel and nest its embedded dependencies under it.
Redirect external requirements to matching libraries the wheel ships.
Hoist the remaining requirements to the top level, preserving distinct versions or ranges.
Merge both graphs and prefix nested refs with the parent ref.

### Publish

Run `normalize` and `validate` after embedding.
Stop on failed [conformance checks](../sbom-pipeline/README.md#conformance-checks) and report review findings with their `bom-ref` values.

For a registry crate, put the validated document at `sbom.cdx.json` in the package root.
Add that path to the existing `[package].include` list in `Cargo.toml` if present.
Preserve the other package files and keep intermediate reports out of the archive.
Cargo checks for uncommitted package files.
For a Git checkout, commit the validated file with the release inputs and check that regenerating it leaves the tree clean.

Run [`cargo package --locked --list`](https://doc.rust-lang.org/cargo/commands/cargo-package.html) and `cargo package --locked`.
Compare the packaged bytes with the validated file before publishing from the same inputs.

```bash
tar -xOzf target/package/sample-format-1.2.0.crate sample-format-1.2.0/sbom.cdx.json |
  cmp - sbom.cdx.json
```

For a download, publish the SBOM alongside its artifact with its own checksums and signature.
