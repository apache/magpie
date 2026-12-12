<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-03 · Attest the published bytes

Each release file and image needs verifiable build provenance and a software bill of materials (SBOM).

- **Files** Match the subjects of both attestation steps to the final file paths and image digests used for publication.
  Check that the verification instructions for `gh attestation verify` refer to those same subjects.

**Pitfall** Repacking an archive after attestation changes the digest consumers verify.

## Change routes

- **All profiles** Propose a workflow PR generating both attestations after the final packaging step.
