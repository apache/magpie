<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**

- [tools/sbom-pipeline-python/](#toolssbom-pipeline-python)
  - [Prerequisites](#prerequisites)
  - [Detect](#detect)
  - [Generators and configure](#generators-and-configure)
  - [Field coverage by rule](#field-coverage-by-rule)
  - [Embedded parts](#embedded-parts)
  - [Publish channel](#publish-channel)
  - [Usage](#usage)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

# tools/sbom-pipeline-python/

**Capability:** contract:sbom-pipeline

**Kind:** implementation

**Vendor:** Python

Python adapter for [`contract:sbom-pipeline`](../sbom-pipeline/README.md).
It describes how a Python project produces one reproducible CycloneDX 1.7 JSON
SBOM per distributable artifact (wheel or sdist) and attaches it through the
Python packaging channel (**PEP 770**).

## Prerequisites

- **Runtime:** Python 3.10+ (or the project's supported Python version) and a
  PEP 517 build frontend (`build`, `uv build`, or equivalent).
- **CLIs:** The project's chosen Python SBOM generator (for example,
  `cyclonedx-py` from `cyclonedx-bom`).
- **Credentials / auth:** None for SBOM generation.
- **Network:** Only what the build environment uses to resolve Python
  dependencies from PyPI or a configured index.

## Detect

`detect(checkout)` recognizes a Python project when the checkout contains any of:

- `pyproject.toml` (PEP 518 / PEP 621 build metadata)
- `setup.py` or `setup.cfg` (legacy setuptools metadata)

Distributable artifacts are identified from the project's build output:

- **Wheels** (`dist/*.whl`) — one SBOM per wheel, distinguished by the
  `file_name` qualifier on its `pkg:pypi/...` subject `purl`.
- **Source distributions** (`dist/*.tar.gz`) — covered as Python sdists when
  distributed alongside wheels, or by rule 7 when they are the source release.

## Generators and configure

The contract takes no position on which generator a project uses.
Known example generator for Python:

| Generator | Checked against | Native CycloneDX 1.7 | Notes |
| --- | --- | --- | --- |
| `cyclonedx-py` (`cyclonedx-bom`) | `9.0.2` | Yes (with `--sv 1.7`; default is `1.6`) | Reads an installed environment, `requirements.txt`, or `poetry`/`pipenv` lock files. Supports `--output-reproducible` (reads `SOURCE_DATE_EPOCH`), `--pyproject <file>` (PEP 621 / PEP 639), and `--add-python-runtime` (`isExternal` in 1.7+). |

For Python, `configure(artifact)` is intentionally a **post-build CI step**
(run after `uv build` produces the wheel and in a clean runtime
environment) rather than a `pyproject.toml` edit, because PEP 517 build
backends do not standardize a CycloneDX plugin hook. Run the generator once
per wheel so each artifact gets its own SBOM file (named after the wheel):

```bash
cyclonedx-py environment \
  --of JSON \
  --sv 1.7 \
  --output-reproducible \
  --pyproject pyproject.toml \
  -o "dist/<wheel-name>.cdx.json"
```

## Field coverage by rule

The contract's shared `normalize(sbom)` operation covers only: `supplier`,
`serialNumber`, `metadata.timestamp`, deterministic `bom-ref`s, canonical
ordering, and removing `scope: excluded` components. Items outside that list
are marked below as generator/build responsibilities or open gaps.

| Rule | Filled by `cyclonedx-py` / build step | Filled by contract `normalize` | Gap (not covered by `normalize` today) |
| --- | --- | --- | --- |
| **1. Format and granularity** | Writes one CycloneDX JSON file per wheel (`dist/<wheel-name>.cdx.json`) when invoked per wheel in `configure` | — | Schema upgrade from 1.6 to 1.7 (when `cyclonedx-py` does not emit 1.7 natively) and checking one-SBOM-per-artifact are not listed in `normalize` today. |
| **2. Subject (`metadata.component`)** | Component `type`, `name`, `version` (when run against the built package) | `supplier` | Setting `pkg:pypi/...` subject `purl` with the wheel's `file_name` qualifier, SPDX `licenses` expression, and `metadata.lifecycles: [{"phase": "build"}]` must be emitted by the generator/post-build step or added to `normalize`. |
| **3. Components** | Resolved runtime packages with `name`, `version`, `purl` (`pkg:pypi/...`), `hashes` (when present in lockfile/environment), and `dependencies`; running in a runtime-only environment excludes build/test-only deps | Deterministic `bom-ref`s and removal of `scope: excluded` components | Normalizing non-SPDX license names to SPDX expressions/IDs is not part of `normalize` today (flagged for review by C5). |
| **4. Assemblies** | Python dependency graph | — | Nesting embedded content (vendored packages, native libraries) and hoisting external requirements (`isExternal: true`) are handled by `embed(container, part)` and generator configuration, not `normalize`. |
| **5. Reproducibility** | None (random UUID / wall-clock timestamp / tool-dependent order) | Deterministic UUIDv5 `serialNumber` from the subject `purl`, `version: 1`, `metadata.timestamp` from `SOURCE_DATE_EPOCH`, and canonical array ordering | Stripping host-specific absolute paths/cache locations must be handled by the generator/build environment or added to `normalize`. |
| **6. Distribution** | Writes raw JSON file | — | Handled by `publish` (see [Publish channel](#publish-channel)). |
| **7. Source releases** | Not produced by `cyclonedx-py` | — | Produced by the shared `generate-source` operation against the source tree, `LICENSE`, and `NOTICE`. |

## Embedded parts

When Python packages are bundled inside another ecosystem's artifact (for
example, a Python runtime or helper package shipped inside a container image or
archive), run the generator against **only** the bundled environment and pass
the normalized output as `part` to `embed(container, part)`:

- Embedded Python dependencies become nested `components[]` under the Python
  component inside the container's SBOM.
- Any dependency required from the host/container environment stays at the
  container's top-level `$.components` with `isExternal: true`.

## Publish channel

- **Wheels (PEP 770):** place the normalized SBOM JSON inside the wheel's
  `<distribution>-<version>.dist-info/sboms/` directory (for example,
  `my_pkg-1.2.0.dist-info/sboms/my_pkg.cdx.json`).
  Because every file in a wheel must be listed with its hash in
  `.dist-info/RECORD`, either configure the build backend to write the SBOM
  during the build, or unpack and repack the built wheel so `RECORD` is
  regenerated (for example, `wheel unpack`, copy the SBOM into
  `.dist-info/sboms/`, then `wheel pack`).
  Compute the wheel's checksums and signature **after** the SBOM has been added.
- **Download area / sdists:** publish the SBOM beside the artifact with the
  same checksum and signature mechanism used for the artifact itself.

## Usage

Generate and inspect a raw SBOM for a Python environment:

```bash
cyclonedx-py environment --of json -o dist/sbom.cdx.json
```

Then run the shared `normalize`, `validate`, and (if needed) `embed` operations
from [`contract:sbom-pipeline`](../sbom-pipeline/README.md#operations).
