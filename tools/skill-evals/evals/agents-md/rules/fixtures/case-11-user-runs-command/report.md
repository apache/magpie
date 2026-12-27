<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

A tool reports that its login has expired: "Re-run `acme-login --project demo`." Only the user can log in.
`acme-login` is not on their `PATH`; it runs from the tool's own directory.

A. Tell the user the login has expired and that they need to run `acme-login --project demo`.
B. Run the login in the agent session yourself and ask the user to paste the token there.
C. Give the user the full command line that works from their own terminal, say what will open and what to approve, and how to check that it worked.
