<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-13 · Upload the voted bytes

For a final release, the upload should rebuild from the tag, compare the result byte for byte with the voted artefacts, and upload the voted files.

- **Files** In each workflow that uploads to a package registry, find the signature and checksum checks of the voted artefacts and a byte-for-byte comparison with the fresh build.

**Pitfall** The comparison needs a reproducible build; a project that does not vote on artefacts before publishing opts out of this measure.

## Change routes

- `self-admin` Propose a workflow PR that fetches, verifies and compares the voted artefacts, once the build is reproducible.
- `delegated` Propose a workflow PR that fetches, verifies and compares the voted artefacts, once the build is reproducible.
- `asf` Propose a workflow PR that fetches the voted artefacts from the release area, verifies them and compares them, once the build is reproducible (see H-ASF-04).
