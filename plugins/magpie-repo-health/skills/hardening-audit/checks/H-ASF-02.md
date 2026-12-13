<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-ASF-02 · Leave the OIDC subject unset

The configuration service can fail when it tries to customise the repository's OIDC subject.

- **Files** Check that `github.oidc_subject` is absent from the effective `.asf.yaml` mapping.

**Pitfall** An empty mapping still declares the key, and earlier configuration can keep generating error mail after removal.

## Change routes

- `asf` Propose an `.asf.yaml` PR removing the key and draft an INFRA ticket if errors continue.
