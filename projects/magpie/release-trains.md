<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Apache Magpie: release trains](#apache-magpie-release-trains)
  - [Trains](#trains)
  - [Releases](#releases)
  - [Release Manager roster](#release-manager-roster)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Apache Magpie: release trains

Release-train identity and the Release Manager roster the release
skills (and the security family) read. Template:
[`projects/_template/release-trains.md`](../../plugins/magpie-setup/templates/release-trains.md).

## Trains

Magpie separates ongoing development on `main` from release lines.
Fixes land on `main` first, are cherry-picked (`git cherry-pick -x`)
onto the line's `vX-Y-test` integration branch, and are promoted by
fast-forward onto `vX-Y-stable`, where every release tag is cut.

| Train | Branches | Status | Supported |
|---|---|---|---|
| `0.9` | `v0-9-test` / `v0-9-stable` | active | Latest `0.9.x` release only (stabilisation and security/bug fixes; remains supported for security fixes for a PMC-set window after `1.0.0`) |
| Next (`0.10` / `1.0`) | `main` | development | Unreleased `.dev` snapshots only; every change lands here first |

**Support policy:** Only the latest release of each supported line
receives fixes (recorded in [`SECURITY.md`](../../SECURITY.md)).
When a line reaches end-of-life, its status here moves to `eol` and its
`vX-Y-test` / `vX-Y-stable` branches remain as a read-only record.

## Releases

| Version | Train | Release Manager | Notes |
|---|---|---|---|
| `0.1.0` | `0.x` (`main`) | Jarek Potiuk (`potiuk`) | First Apache Magpie release (prior to release-train branches; superseded by `0.9`). |
| `0.9.0` | `0.9` | Jarek Potiuk (`potiuk`) | First release on the `v0-9-stable` line. |

## Release Manager roster

Any PMC member may serve as Release Manager. The RM for a given release
is recorded in the *Releases* table above. Jarek Potiuk (`potiuk`),
PMC Chair, is the RM for the first release; RM assignment for
subsequent releases rotates per PMC agreement.

The RM's signing-key fingerprint is **not** stored here — it lives in
the RM's personal `user.md` (`release_manager.gpg_fingerprint`), and
the public half must appear in the project
[`KEYS`](https://dist.apache.org/repos/dist/release/magpie/KEYS) file
and be registered in the ATR platform before the RC is cut.
