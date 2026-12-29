<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [JavaScript SBOM pipeline](#javascript-sbom-pipeline)
  - [Prerequisites](#prerequisites)
  - [Configuration](#configuration)
  - [Operations](#operations)
    - [Detect distributable artifacts](#detect-distributable-artifacts)
    - [Configure the build](#configure-the-build)
    - [Generate the package SBOM](#generate-the-package-sbom)
    - [Embed a JavaScript bundle](#embed-a-javascript-bundle)
    - [Publish](#publish)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# JavaScript SBOM pipeline

**Capability:** contract:sbom-pipeline

**Kind:** implementation

**Vendor:** npm

npm, Yarn and pnpm publish packages with the same `pkg:npm` identity.
The [SBOM pipeline contract](../sbom-pipeline/) gives each package or downloadable bundle its own SBOM.
Use the resolved graph to identify versions, then check the archive and bundler output to find what ships.
The shared `embed`, `normalize` and `validate` operations are still planned.

## Prerequisites

- **Runtime:** The project's Node.js runtime. The examples were checked with Node.js 25.8.0.
- **CLIs:** The project's package manager and generator, plus `tar` and `cmp` to check the archive.
- **Credentials / auth:** The build's credentials for private dependencies and publication.
- **Network:** The configured package registries for installation and publication.

## Configuration

The build supplies `SOURCE_DATE_EPOCH` and the [configured supplier](../sbom-pipeline/README.md#configuration).
The adapter adds no project configuration keys.

## Operations

### Detect distributable artifacts

`detect(checkout)` reads `package.json`, its `packageManager` and `workspaces` fields, `pnpm-workspace.yaml` and the build commands.
Match the install to `package-lock.json` or `npm-shrinkwrap.json`, `yarn.lock` or `pnpm-lock.yaml` in the owning workspace.
Check which packages the release packs and which bundles it copies into downloads or other artifacts.
A private workspace can produce a UI for a WAR even when the workspace itself never goes to a registry.

Take the published name, version and license from the packed `package/package.json`.
For `@example/ui` version `1.2.0`, the subject purl is `pkg:npm/%40example/ui@1.2.0`.
Give separately distributed variants distinct qualifiers, for example `?file_name=ui-browser.zip` for a browser download.

### Configure the build

`configure(artifact)` reuses the project's generator or adds one of these steps to the build after the locked install.
Run the matching command for each output with its own temporary report path outside the package.
The examples use `raw.cdx.json` in the parent directory of a standalone package.

For npm 11.11.0, add [`@cyclonedx/cyclonedx-npm` 7.0.1](https://github.com/CycloneDX/cyclonedx-node-npm/blob/v7.0.1/README.md)
to `devDependencies` and update the lockfile.
Keep the generator installed during the build.

```sh
npm exec -- cyclonedx-npm --omit dev --spec-version 1.7 --output-format JSON \
  --output-reproducible --output-file ../raw.cdx.json
```

For Yarn 4.19.0, import `yarn-plugin-cyclonedx.cjs` from
[`@cyclonedx/yarn-plugin-cyclonedx` 3.4.0](https://github.com/CycloneDX/cyclonedx-node-yarn/blob/v3.4.0/README.md)
once with `yarn plugin import ./yarn-plugin-cyclonedx.cjs`.
Commit the resulting `.yarn/plugins` entry and `.yarnrc.yml` change.
Select 1.7 explicitly because this plugin defaults to 1.6.

```sh
yarn cyclonedx --production --spec-version 1.7 --output-format JSON \
  --output-reproducible --output-file ../raw.cdx.json
```

For pnpm 11.20.0, add the built-in [SBOM command](https://pnpm.io/cli/sbom) to the build.

```sh
pnpm sbom --prod --sbom-format cyclonedx --out ../raw.cdx.json
```

In a workspace, scope the command to the releasing package and verify `metadata.component` before using the graph.
The following results come from a private root with `@example/ui` and an unrelated sibling.

| Workspace selection | Subject and graph |
|---|---|
| `cyclonedx-npm --workspace @example/ui` | The private root remains the subject. Promote the selected workspace component to the subject, keep its reachable graph and drop the root and its edge. |
| `yarn workspace @example/ui cyclonedx` | The selected workspace is the subject. Its `bom-ref` contains the workspace path. |
| `pnpm --filter @example/ui sbom` | 11.20.0 selects the package as subject. 11.0.9 attached the selected dependencies directly to the private root. In that case rebuild the subject from the packed manifest and redirect the root edges. |

Keep the format and production flags from the standalone commands.

### Generate the package SBOM

`generate(artifact)` checks the production graph against the actual payload.
For example, a package that imports `is-odd` and `picocolors` and sets `"bundleDependencies": ["picocolors"]`
can ship `package/node_modules/picocolors/` in its npm tarball.
List `picocolors` as embedded and `is-odd` and its dependency `is-number` as external.
Check the tarball for each package manager.
The dependency graph alone looks the same when the package ships neither library.

For a bundle, follow the files that contributed bytes to each output in the bundler's manifest.
Include copied code even if it came from `devDependencies`, and omit build tools, test packages and code removed by tree shaking.
Check runtime imports, required peers and optional dependencies for the target platform.
Keep externally supplied requirements at the top level with `isExternal: true`.

| [Contract rule](../sbom-pipeline/README.md#the-rules) | Observed generator output | Work for the build and shared operations |
|---|---|---|
| 1. Format and granularity | Each command writes CycloneDX 1.7 JSON. | `generate` selects the graph for each artifact. |
| 2. Subject | All supply name, version, purl and declared license when present. npm and Yarn default to `application`. pnpm defaults to `library` and records the `build` lifecycle. | Set the published coordinates, artifact type, SPDX license expression and `build` lifecycle. `normalize` adds `metadata.component.supplier`. |
| 3. Components | All supply versions, purls, license metadata and dependency edges. npm and pnpm recorded SHA-512 hashes on distribution references. Yarn supplied no archive hashes in the sample. | Fill missing SPDX licenses and component hashes from available package artifacts. `normalize` removes excluded entries and derives refs from purls, prefixing nested refs. Rewrite edges and include every component, even leaves. |
| 4. Assemblies | The generators describe resolved dependencies. | `generate` classifies the packaged files and runtime requirements. `embed` merges the assemblies below. |
| 5. Reproducibility | All write document version `1`. The reproducible flags omit timestamps and serial numbers. pnpm supplies the current time and a random UUID. | Remove host paths and cache details. `normalize` sets the timestamp from `SOURCE_DATE_EPOCH`, derives a UUID v5 from the subject purl and sorts arrays. |
| 6. Distribution | Each command writes an intermediate file. | `publish` includes the validated JSON in the package or beside the download. |
| 7. Source releases | These commands describe packages. | Shared `generate-source` inventories files under other terms, checks `LICENSE` and `NOTICE` and records `pre-build`. The source purl remains open. |

### Embed a JavaScript bundle

When a WAR includes a UI, generate the UI part from the exact bundle copied into the WAR.
For example, an esbuild metafile can list `picocolors` in the output's `inputs` and `is-odd` as an external import.
Pass the UI part to `embed(container, part)` so the UI becomes a component of the WAR and `picocolors` nests under the UI.
Point the UI's external edges at matching packages the container ships.
Hoist any remaining external requirements to the top level, keeping distinct versions or ranges and their edges.
Merge the graphs before normalizing and validating the WAR's SBOM.

### Publish

Run `normalize` and `validate` before `publish(artifact, sbom)`.
Stop on a failed [conformance check](../sbom-pipeline/README.md#conformance-checks) and report review findings with their `bom-ref` values.

For registry packages, stage the validated file at `sbom.cdx.json` in the package root.
Include it in the `files` allowlist if present and check ignore rules.
Pack with `npm pack`, `yarn pack` or `pnpm pack` and inspect the final tarball.

```sh
tar -tzf "$archive"
tar -xOzf "$archive" package/sbom.cdx.json | cmp - sbom.cdx.json
```

Verify that the payload still matches the inventory and publish the checked tarball.
For a download, put the SBOM beside the artifact with its own checksums and signature.
