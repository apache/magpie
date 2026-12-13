<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-07 · Publish signatures and checksums

Consumers should be able to authenticate each release file and check its integrity.

- **External** Match published artefacts to their detached signatures and checksum files and verify they refer to the final distributed bytes.

**Pitfall** A signature on a source tag does not cover a separately built archive.

## Change routes

- `self-admin` Include signing and checksum verification in the release checklist before publication.
- `delegated` Ask the release owners to include signatures and checksums for the missing artefacts.
- `asf` Follow the release process in H-ASF-04 for the signing key and distribution location.
