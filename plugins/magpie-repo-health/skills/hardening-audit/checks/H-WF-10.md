<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-10 · Treat a second checkout as data

A privileged job processing another branch should use tools and configuration from a trusted ref.

- **Files** For each job with secrets or write access, follow checkout refs, paths, working directories and tool configuration lookup.
  Verify the other tree supplies only input files.

**Pitfall** Even a trusted binary can load a plug-in or configuration from the input directory.

## Change routes

- **All profiles** Propose a workflow PR with separate checkout paths, explicit trusted tools and local configuration discovery disabled.
