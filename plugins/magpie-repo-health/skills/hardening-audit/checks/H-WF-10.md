<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-WF-10 · Treat a second checkout as data

A privileged job processing another branch should use tools and configuration from a trusted ref.

## Why it matters

**What it is.** A job with secrets or write access that processes another branch checks it out as plain input files, and runs its tools and their configuration from a separate, trusted checkout.

**What it protects.** The job's secrets and write token, from code hidden in the branch it processes.

**If you skip it.** A contributor can put a script, a tool plug-in or a configuration file in their branch that your privileged job then loads and runs with its secrets.

**Before you turn it on.** The job's tools need their own checkout path and an explicit configuration, so commands that found their configuration in the working directory have to be told where it is.
Even a trusted tool can load a plug-in from the input directory, so turn off that lookup for each tool the job runs.
The change is a workflow pull request.

## How it is checked

- **Files** For each job with secrets or write access, follow checkout refs, paths, working directories and tool configuration lookup.
  Verify the other tree supplies only input files.

**Pitfall** Even a trusted binary can load a plug-in or configuration from the input directory.

## Change routes

- **All profiles** Propose a workflow PR with separate checkout paths, explicit trusted tools and local configuration discovery disabled.
