<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-MN-04 · Verify settings after changes

The next audit compares each requested setting with the value GitHub now enforces.

- **GitHub API** Match each change since the previous run to a fresh read of the same field and target.
  Record the expected and observed values separately, leaving unreadable fields UNKNOWN.

**Pitfall** A successful write receipt or a cached response from before the change cannot confirm the live value.

## Change routes

- **All profiles** List mismatches and fields needing confirmation in the summary for the responsible owner.
