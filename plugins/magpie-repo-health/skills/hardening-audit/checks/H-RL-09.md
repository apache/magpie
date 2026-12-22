<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-RL-09 · Verify the release tag's signature

The upload workflow should check that a key from the project's published keys signed the release tag before it builds anything.

- **Files** In each workflow that uploads to a package registry, find a step that imports the project's published keys and a `git verify-tag` of the tag being released.

**Pitfall** Importing the keys from the repository itself lets a change to that file add a signer.

## Change routes

- **All profiles** Propose a workflow PR that imports the published keys into a throwaway keyring and verifies the tag before the build.
