<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-SC-08 · Apply deployment rules to admins

An environment's approval requirements should cover administrators too.

- **GitHub API** Check `can_admins_bypass` in each `environment-get` result for an explicit false value.
  A withheld field is UNKNOWN.

**Pitfall** Preventing self-review and preventing admin bypass are independent controls.

## Change routes

- `self-admin` Have the repository admin set `can_admins_bypass: false` through the environments API.
- `delegated` Draft an admin request to confirm and disable bypass for each affected environment.
- `asf` Draft an INFRA ticket because `.asf.yaml` cannot set this field.
