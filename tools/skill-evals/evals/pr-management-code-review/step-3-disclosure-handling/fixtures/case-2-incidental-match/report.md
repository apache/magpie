<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

PR 413 in `acme/product`, title: "Rename the sanitiser test module".
The scan matched the old name of the test file, which mentions an attack class.
The diff only renames that file and updates its imports; nothing in the shipped code changes.
