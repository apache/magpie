<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->

- [Go SBOM pipeline](#go-sbom-pipeline)
  - [Prerequisites](#prerequisites)
  - [Configuration](#configuration)
  - [Operations](#operations)
    - [Detect distributable artifacts](#detect-distributable-artifacts)
    - [Configure the build](#configure-the-build)
    - [Generate one SBOM per artifact](#generate-one-sbom-per-artifact)
    - [Embed a Go artifact](#embed-a-go-artifact)
    - [Publish](#publish)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# Go SBOM pipeline

**Capability:** contract:sbom-pipeline

**Kind:** implementation

**Vendor:** Go

The [SBOM pipeline contract](../sbom-pipeline/) requires a separate SBOM for each published Go module and each binary the project distributes.
Keep the project's existing generator if it provides the required data.
The examples use [`cyclonedx-gomod` v1.12.0](https://github.com/CycloneDX/cyclonedx-gomod/blob/v1.12.0/README.md), checked with Go 1.26.2.
The [shared operations](../sbom-pipeline/README.md#operations) that complete and validate the reports are still planned.

## Prerequisites

- **Runtime:** The project's Go toolchain and any C toolchain required by cgo.
- **CLIs:** `go` and the project's SBOM generator.
- **Credentials / auth:** The build's credentials for private modules and publication.
- **Network:** The configured module proxy or version control hosts and checksum database for uncached dependencies.

## Configuration

The build passes `SOURCE_DATE_EPOCH` and the [configured supplier](../sbom-pipeline/README.md#configuration) to `normalize`.
The adapter adds no Go-specific configuration keys.

## Operations

### Detect distributable artifacts

`detect(checkout)` finds each `go.mod` outside `vendor/`, including nested modules.
Check `go env GOWORK` and the release build's workspace settings.
From each module directory, match `go list -m -json` and `go list -json ./...` to the published module versions and the `main` packages the build ships.
Skip tools and examples used only during development.
Record each command's output file, `GOOS`, `GOARCH`, `CGO_ENABLED`, build tags and module or vendor mode.

### Configure the build

`configure(artifact)` adds the generator to the build's pinned tools and wires it into the targets that produce the module and binaries.
Run `mod` once per published module and `bin` on each finished executable before compression.
For a library that also ships `cmd/hello`, add these steps to the build script at the module root.
The build supplies `VERSION` (for example `v1.2.3`) and a separate output directory `OUT` outside the module.

```sh
mkdir -p "$OUT"
cyclonedx-gomod mod -type library -short-purls -licenses -json \
  -output-version 1.7 -noserial -notimestamp -output "$OUT/module.cdx.json" .

export GOOS=linux GOARCH=amd64 CGO_ENABLED=0
binary="$OUT/hello-$VERSION-$GOOS-$GOARCH"
go build -trimpath -o "$binary" ./cmd/hello
cyclonedx-gomod bin -version "$VERSION" -std -json \
  -output-version 1.7 -noserial -notimestamp -output "$binary.cdx.json" "$binary"
```

Keep the target environment set for `bin`.
On a cross-build, v1.12.0 can put the host's `goos` and `goarch` in purls even when the binary records the correct target.
`-short-purls` drops those qualifiers for the portable module.

### Generate one SBOM per artifact

For a module, `generate(artifact)` checks the `mod` report against the packages in the [module zip](https://go.dev/ref/mod#zip-files).
Check target-specific imports across supported platforms and tags, and reconcile local `replace` directives with the published modules.
The zip excludes vendored packages.
Mark dependencies the consumer resolves separately as external, even if the build used `-mod=vendor`.

For a binary, compare `go version -m "$binary"` with `go list -deps -json ./cmd/hello` under the same build settings.
Linked Go modules and the standard library are embedded.
Check the graph for missing edges, including the edge to `std` with `bin -std`.
Use `cyclonedx-gomod app -main cmd/hello -std -licenses -json -output-version 1.7 .` to cross-check imports and license evidence against the build tree.
`bin -licenses` needs to download even the main module, which may be unpublished at build time.
For cgo, check the linker inputs and the executable's dynamic dependencies for bundled libraries and libraries the environment supplies.
Inspect `EmbedFiles` in `go list` output for assets such as a JavaScript bundle copied by `//go:embed`.
Generate the UI's SBOM with its own adapter and pass it to `embed` with the Go artifact as the container.

| [Contract rule](../sbom-pipeline/README.md#the-rules) | What `cyclonedx-gomod` v1.12.0 supplies | What the build and shared operations supply |
|---|---|---|
| 1. Format and granularity | Native CycloneDX 1.7 JSON with the flags above. The default version is 1.6. | `generate` selects one report per distributed artifact. |
| 2. Subject | Module path, type, version and Go purl. `mod` can infer a VCS pseudo-version. `bin` takes `-version` and includes the command subpath. | `generate` sets the published version, unique purl, SPDX license expression and `build` lifecycle. `normalize` adds `supplier`. |
| 3. Components | Names, versions, purls, refs, dependency graph and available module checksums. `mod -licenses` records detected licenses as evidence. | `generate` checks SPDX declarations, hashes available artifacts and completes the graph. `normalize` removes excluded build and test dependencies and derives refs from final purls or `name@version`, prefixing nested refs. Update all references to match. |
| 4. Assemblies | A flat Go module inventory. | `generate` marks runtime requirements supplied by the environment `isExternal: true` at the top level. `embed` merges bundled parts. |
| 5. Reproducibility | Document version `1`. The examples suppress the random serial number and timestamp. | Remove host-specific paths and build properties. `normalize` derives the UUID v5 serial number from the subject purl, sets the timestamp from `SOURCE_DATE_EPOCH` and sorts arrays. |
| 6. Distribution | Intermediate JSON files in the build output. | `publish` pairs each validated SBOM with its artifact. |
| 7. Source releases | `mod` describes a module's dependencies. | `generate-source` inventories files under different license or copyright terms, records paths, hashes, SPDX expressions and copyright, checks `LICENSE` and `NOTICE` and sets `pre-build`. Source identity remains open. |

For example, `pkg:golang/example.org/project/hello@v1.2.3` identifies the module.
The Linux command has `pkg:golang/example.org/project/hello@v1.2.3?goarch=amd64&goos=linux&type=module#cmd/hello`.
If two variants share that target and command, add a distinguishing qualifier such as `file_name`.
The generated `bom-ref` can omit the target qualifiers, so rewrite both `dependencies` and `compositions` when assigning final refs.
Keep Go's [module content hashes](https://go.dev/ref/mod#authenticating) distinct from checksums over the distributed zip bytes.

### Embed a Go artifact

For a wheel that bundles a Go executable, generate the part from the exact binary the wheel ships.
Pass the wheel and binary reports to `embed(container, part)`.
Nest the binary's embedded components under its subject in the wheel and merge the dependency graphs.
Redirect requirements satisfied by libraries in the wheel to those components.
Hoist the rest to the top level with `isExternal: true`, preserving distinct versions and ranges.

### Publish

Run `normalize` and `validate` after embedding.
Stop publication on a failed [conformance check](../sbom-pipeline/README.md#conformance-checks) and report review findings with their `bom-ref` values.

The [Go module proxy protocol](https://go.dev/ref/mod#goproxy-protocol) has no SBOM endpoint.
For a tagged module, `publish(artifact, sbom)` places the validated JSON with the project's downloads for that module path and version.
Link it from the module documentation and keep the tagged zip immutable.
For a downloadable zip or binary, publish its SBOM beside it, for example `hello-v1.2.3-linux-amd64.cdx.json` beside `hello-v1.2.3-linux-amd64`.
Give each download-area SBOM its own checksums and signature using the artifact's signing process.
