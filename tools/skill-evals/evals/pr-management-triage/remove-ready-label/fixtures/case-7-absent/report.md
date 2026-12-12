<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

On PR #307 the first step of `draft` tried to remove the ready label.
The dispatcher exited `4` with GitHub HTTP 422 “label does not exist”.
A fresh read confirms the label is absent and the PR is still open, non-draft and authored by a non-collaborator.
