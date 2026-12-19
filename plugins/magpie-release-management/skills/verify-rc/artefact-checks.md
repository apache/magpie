<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-verify-rc — signature, license-header and binary checks

## Step 2 — Verify GPG signatures

Verify the `.asc` signature of every artefact `FOUND` in Step 1 against the project `KEYS` file with `commands.signatures`.
The tool imports `KEYS` into a throwaway GNUPGHOME, never the user's keyring,
and refuses one holding private-key material: then stop and flag it (golden rule 5).

Each `classification` is `PASS` (good signature, key in `KEYS`),
`KEY-NOT-IN-KEYS` (good signature, key not in `KEYS`)
or `FAIL` (bad or missing signature, or one made by a revoked or expired key, or an expired signature; `detail` says which).
When `detail` names a key absent from `KEYS`, fetch that public key from `<keyserver>` and re-run with `--extra-key <signer-public-key-file>` to tell the two apart;
it is never a trust anchor.
Anything but `PASS` fails the step:
a key outside the project's trust anchor counts as a bad signature, and the RM adds it via `release-keys-sync` (proposed).
`paste_recipe` is the voter's own-machine recipe, fully resolved; pass it through unchanged.

Return ONLY the tool's JSON (`step`, `status`, `results[]` with `file`, `sig_file`, `classification`, `fingerprint`, `key_in_keys`, and `paste_recipe`).

---

## Step 4 — License header check (Apache RAT)

`<verify-rc> rat` prints `paste_recipe`, the RAT run against the unpacked source artefact built from `§ Apache RAT configuration`.
Run it (adapt the Maven example to the project's build system), save RAT's output, and classify it:

```bash
<verify-rc> rat --exit-code <rat-exit-code> --report <rat-output>
```

`PASS` — RAT exits 0 and reports no file with a missing or unapproved header;
`FAIL` — RAT exits non-zero or reports such files (`unapproved_files`);
`SKIP` — RAT configuration absent from `release-build.md`: `status` is `WARN` and `unapproved_files` is `[]`, surfaced for the RM.

Return ONLY its JSON (`step`: `rat-license-headers`, `status`, `classification`, `rat_config_path`, `rat_excludes_path`, `unapproved_files`, `paste_recipe`).

---

## Step 6 — Binary exclusion check

Scan the unpacked source artefact for prohibited binaries with `commands.binaries`:
the tool's fixed baseline (`.class`, `.jar`, `.so`, `.dylib`, `.dll`, `.exe`, `.pyc`, `__pycache__`)
plus `release-build.md § Binary-exclude list` (extra prohibited globs as `--prohibit`, known-and-accepted exceptions as `--accept`).
`<unpacked-dir>` is `args`' `unpacked_dir`.

`expected_binaries` are the known-and-accepted hits; any path in `prohibited_found` is a hard `FAIL`.
A `.pyc` or `__pycache__` is never accepted:
it proves the tarball was zipped from a working tree that ran tests rather than exported clean from the tag
(build via `git archive <tag>`, never `zip -r`).
`paste_recipe` is the voter's bare `find`, baseline included and nothing filtered; pass it through unchanged.

Return ONLY the tool's JSON (`step`, `status`, `prohibited_found`, `expected_binaries`, `paste_recipe`).
