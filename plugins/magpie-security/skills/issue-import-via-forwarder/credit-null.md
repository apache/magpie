<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-via-forwarder — no credit line

From Step 2, when the adapter's `extract_credit()` returns `null`: record *"credit unknown — adapter `<name>` could not extract a credit line from the body"* and pass the empty credit back.
The parent surfaces a *"credit unknown — please confirm before drafting the receipt"* prompt rather than guessing.
