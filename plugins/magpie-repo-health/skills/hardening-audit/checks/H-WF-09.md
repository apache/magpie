<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-09 · Keep executable sources under review

Code used by a workflow should come from a reviewed, pinned copy.

- **Files** Trace external checkouts, download commands and scripts invoked from `run` steps to the files they execute.
  Check that vendored code records its source revision.

**Pitfall** A local wrapper can fetch its real implementation at run time even when the workflow itself contains no URL.

## Change routes

- **All profiles** Propose a PR vendoring the reviewed revision and updating the workflow to use it.
