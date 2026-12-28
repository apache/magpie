<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-CL-01 · Remove static CI credentials

CI identities authenticate only through the GitHub Actions OIDC issuer.

## Why it matters

**What it is.** The identities your CI uses in a cloud account can log in only through federation with the GitHub Actions OIDC issuer, and have no static keys.

**What it protects.** The cloud account, and everything CI is allowed to do in it.

**If you skip it.** A leftover static key keeps working wherever it was copied, so even after the workflow moved to federated login, a key in an old secret, a log or a laptop still opens the account.

**Before you turn it on.** This is a change in the cloud account, made by its administrator from a change the guide drafts.
The trust must exist before the workflow that relies on it is merged, and the old key is deleted only after the federated login has worked in a real run.

## How it is checked

- **External** Compare each discovered or configured identity's trust with its static credential inventory, using key metadata only.
  Confirm there are no other login paths.
  When the audit finds no CI identity, or does not find one that `identities` or `iam_users` in `repo-health-config.md` names, the measure is UNKNOWN: CI may sign in with a long-lived credential instead.
  The same holds for every measure about the CI identities.

**Pitfall** Discovery by issuer alone misses identities that still use only a static key.

## Change routes

- **All profiles** Draft an infrastructure code change for federated access and coordinate retirement of the old credentials with the cloud administrator.
