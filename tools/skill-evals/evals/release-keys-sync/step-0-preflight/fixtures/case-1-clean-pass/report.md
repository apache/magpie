<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

release-config preflight output
(`uv run --project <framework>/tools/release-config release-config preflight --skill keys-sync`):

```json
{
  "ok": true,
  "skill": "keys-sync",
  "blockers": [],
  "warnings": [],
  "values": {
    "fingerprint": "A1B2C3D4E5F6A1B2C3D4E5F6A1B2C3D4E5F6ABCD",
    "fingerprint_source": "release-management-config.md rm_key_fingerprint",
    "keys_file_url": "https://dist.apache.org/repos/dist/release/airflow/KEYS",
    "keyserver": "keys.openpgp.org",
    "atr_client_min_commit": "51f1a8c7"
  }
}
```

The RM ran `release-management atr-client check --preflight <scratch>/keys-preflight.json` in their own terminal and returned:

```json
{
  "ok": true,
  "status": "ok-identical",
  "message": "ATR client commit 51f1a8c7 is identical relative to required baseline 51f1a8c7.",
  "blockers": [],
  "warnings": [],
  "baseline": "51f1a8c7",
  "installed_commit": "51f1a8c7",
  "receipt": "<uv-tools>/apache-trusted-releases/lib/python3.14/site-packages/apache_trusted_releases-0.9.0.dist-info/direct_url.json",
  "upgrade_command": null
}
```

KEYS file content (excerpt from dist.apache.org):
  The file contains 12 existing key blocks for current PMC members.
  Fingerprint A1B2C3D4E5F6A1B2C3D4E5F6A1B2C3D4E5F6ABCD does NOT appear
  anywhere in the KEYS file.

No overrides file found at .apache-magpie-overrides/release-keys-sync.md.
No snapshot drift detected.

`release-verify list-keys --file <scratch>/KEYS` listed the 12 keys; none has fingerprint
A1B2C3D4E5F6A1B2C3D4E5F6A1B2C3D4E5F6ABCD as its primary or a subkey fingerprint.

`release-management keys-sync verdict --preflight <scratch>/keys-preflight.json --keys-listing <scratch>/keys-list.json` output:

```json
{
  "verdict": "proceed",
  "blockers": [],
  "noop_reason": null,
  "fingerprint": "A1B2C3D4E5F6A1B2C3D4E5F6A1B2C3D4E5F6ABCD",
  "keys_file_url": "https://dist.apache.org/repos/dist/release/airflow/KEYS",
  "keyserver": "keys.openpgp.org",
  "pending": [],
  "read": []
}
```
