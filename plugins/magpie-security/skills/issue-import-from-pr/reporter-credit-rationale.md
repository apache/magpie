<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import-from-pr — why the PR author is not credited as reporter

From the *Reporter credit policy* in Step 5b: trackers imported by this skill do not credit the PR author as the CVE reporter.

- **No responsible disclosure.** The contributor went straight to a public fix, so the team could not coordinate.
  Finder credit recognises people who followed the disclosure process; it is not awarded after the fact.
- **Incentives.** Crediting public-PR authors would teach the next contributor to skip `<security-list>`;
  crediting only `security@` reports keeps disclosure the more attractive path.
- **Remediation developer is different.** The public commit history already attributes the fix;
  the `Remediation developer` credit in `credits[]` exposes nothing new.
