<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Blocked — configuration incomplete

| Symptom | Likely cause | Remediation |
|---|---|---|
| Pre-flight blocked — prohibited digest | `release-build.md` lists `md5` or `sha1` | Remove the prohibited digest from `release-build.md`; only `sha256` and `sha512` are accepted, and at least one is required |
| `release-build.md` missing or incomplete | Adopter has not filled out the template | Complete `<project-config>/release-build.md` before running this skill |
| `signing_key_fingerprint` empty | No release key fingerprint configured | Set `release_manager.gpg_fingerprint` in `user.md` (preferred), or `rm_key_fingerprint` in `release-management-config.md` |
