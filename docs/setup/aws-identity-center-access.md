<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [AWS account access through IAM Identity Center](#aws-account-access-through-iam-identity-center)
  - [Identity Center: permission sets and MFA](#identity-center-permission-sets-and-mfa)
    - [Permission sets in Terraform](#permission-sets-in-terraform)
  - [Retire IAM users and access keys](#retire-iam-users-and-access-keys)
  - [Your own sign-in: `aws-vault`](#your-own-sign-in-aws-vault)
    - [macOS](#macos)
    - [Linux](#linux)
    - [Profiles in `~/.aws/config`](#profiles-in-awsconfig)
    - [Daily use](#daily-use)
  - [Agent access: a read-only wrapper](#agent-access-a-read-only-wrapper)
    - [`refresh`](#refresh)
    - [`aws-ro`](#aws-ro)
    - [Sandbox settings](#sandbox-settings)
    - [Each agent session](#each-agent-session)
  - [Relation to `vetted-op-cloud`](#relation-to-vetted-op-cloud)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# AWS account access through IAM Identity Center

This page is for maintainers who look after a project's AWS account and want both themselves and their coding agents to reach it without a long-lived secret anywhere.
For the step-by-step guide to give each maintainer once they have an account, see [Set up your AWS access for use with Magpie](aws-access-guide.md).
The end state:

| Who | Signs in with | Credential | Lifetime | Where it is kept |
|---|---|---|---|---|
| Maintainer | IAM Identity Center, MFA on every sign-in | role credentials of a permission set | one hour | the OS keychain, through `aws-vault` |
| Coding agent | nothing; it never signs in | temporary credentials of the read-only permission set, exported by the maintainer | what is left of the hour | a per-project directory the agent can read but not write |

No IAM user has a console password or an active access key, and no file on disk holds a single sign-on token.
The agent sees only the read-only credentials the maintainer exported for it; it cannot reach the single sign-on token, another profile or another role.

This complements the secure setup in [`secure-agent-setup.md`](secure-agent-setup.md): its `permissions.deny` list already keeps the agent out of `~/.aws` and away from a direct `aws` call, and this page adds the narrow, read-only way back in.
The repo-health cloud checks have their own login path, described in [Single sign-on access for the cloud CLIs](../repo-health/cloud-login.md); see [Relation to `vetted-op-cloud`](#relation-to-vetted-op-cloud).

## Identity Center: permission sets and MFA

**Administrator, once.**

1. Enable IAM Identity Center as an **organization instance** in the management account of the AWS Organization that holds the project's account.
2. In **Settings → Authentication → Multi-factor authentication**, prompt users for MFA **every time they sign in**, allow **security keys and built-in authenticators** (a passkey: Touch ID, Windows Hello or a hardware security key) and **authenticator apps** (TOTP), and require a user without a registered device to register one at sign-in.
   These settings have no Terraform resource; set them in the console.
3. Create the users (or connect your identity provider) and two permission sets, both with a **one-hour session** (`PT1H`):
   - a read-only set, named so that its name contains `ReadOnly` or `Read-Only` (the agent's `refresh` script below checks the role name, and the role is called `AWSReservedSSO_<permission-set-name>_<suffix>`);
   - an administrator set, assigned only to the people who apply infrastructure changes.
4. Where the project denies a service outright (for example a model-hosting service it never uses), create a customer-managed policy with that deny in every assigned account, under the same name, and attach it to both permission sets as a customer-managed policy reference.
5. Give the read-only set an `InspectOwnRole` statement, so the `refresh` script can check what its own role may do.
   Add it as the set's inline policy unless the set's managed policy already allows both calls:

   ```json
   {
     "Sid": "InspectOwnRole",
     "Effect": "Allow",
     "Action": ["iam:GetRole", "iam:SimulatePrincipalPolicy"],
     "Resource": "arn:aws:iam::<account-id>:role/aws-reserved/sso.amazonaws.com/*AWSReservedSSO_<ReadOnlySetName>_*"
   }
   ```

   The `*` after `sso.amazonaws.com/` also covers the region segment Identity Center adds to the role path outside `us-east-1`.

Read-only is not the same as secret-free.
The AWS managed `ReadOnlyAccess` policy reads S3 objects, Systems Manager parameters and log events; if the account holds data an agent must not see, base the read-only set on `ViewOnlyAccess` or a custom policy instead, and add explicit denies for those reads.

### Permission sets in Terraform

Keep the permission sets, their policy attachments and the account assignments in Terraform, in a module of their own with its own state.
An administrator applies it by hand, signed in with the administrator set; no CI workflow applies it, since a workflow that can change permission sets can grant itself any access.
A sketch of the read-only set:

```hcl
data "aws_ssoadmin_instances" "this" {}

locals {
  instance_arn = tolist(data.aws_ssoadmin_instances.this.arns)[0]
}

resource "aws_ssoadmin_permission_set" "read_only" {
  name             = "ReadOnly"
  instance_arn     = local.instance_arn
  session_duration = "PT1H"
}

resource "aws_ssoadmin_managed_policy_attachment" "read_only" {
  instance_arn       = local.instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.read_only.arn
  managed_policy_arn = "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess"
}

resource "aws_ssoadmin_customer_managed_policy_attachment" "read_only_deny" {
  instance_arn       = local.instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.read_only.arn
  customer_managed_policy_reference {
    name = "DenyUnusedServices"
  }
}

resource "aws_ssoadmin_permission_set_inline_policy" "read_only" {
  instance_arn       = local.instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.read_only.arn
  inline_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "InspectOwnRole"
      Effect   = "Allow"
      Action   = ["iam:GetRole", "iam:SimulatePrincipalPolicy"]
      Resource = "arn:aws:iam::${var.account_id}:role/aws-reserved/sso.amazonaws.com/*AWSReservedSSO_ReadOnly_*"
    }]
  })
}
```

The administrator set is the same with `AdministratorAccess`, and each person gets an `aws_ssoadmin_account_assignment` per set and account.

## Retire IAM users and access keys

Once every maintainer signs in through Identity Center, take the old ways in away.
Signed in with the administrator set, for each IAM user:

```bash
aws iam list-users --query 'Users[].UserName' --output text
aws iam delete-login-profile --user-name <user>                         # removes the console password
aws iam list-access-keys --user-name <user>
aws iam update-access-key --user-name <user> --access-key-id <key-id> --status Inactive
```

Leave the keys inactive for a while before deleting them, so anything that still used one shows up as a failure you can trace (IAM shows each key's last use).
Workloads that need AWS access get a role instead: GitHub Actions through OpenID Connect, services through their instance or task role.

## Your own sign-in: `aws-vault`

`aws sso login` keeps the single sign-on token in plain text under `~/.aws/sso/cache/`, and the role credentials it derives in `~/.aws/cli/cache/`.
[`aws-vault`](https://github.com/ByteNess/aws-vault) (the maintained fork; `brew install aws-vault` installs it) does the same Identity Center sign-in but keeps the token and the role credentials in the OS keychain.
Never run `aws sso login` for these profiles.

### macOS

Use a dedicated keychain that locks itself, so the credentials are not unlocked with your login keychain all day.
In `~/.zshrc`:

```bash
export AWS_VAULT_BACKEND=keychain
export AWS_VAULT_KEYCHAIN_NAME=aws-vault
export AWS_VAULT_PROMPT=osascript       # prompts as a dialog, which also works under credential_process
```

The first `aws-vault` run creates the keychain.
Then make it lock after 15 minutes of inactivity and on sleep:

```bash
security set-keychain-settings -l -u -t 900 ~/Library/Keychains/aws-vault.keychain-db
```

### Linux

Pick a backend with `AWS_VAULT_BACKEND`, in this order of preference:

- `secret-service` (GNOME Keyring, KeePassXC); set `AWS_VAULT_SECRET_SERVICE_COLLECTION_NAME=aws-vault` to keep the credentials in a collection of their own, which you can lock separately;
- `kwallet`;
- `pass`, with `AWS_VAULT_PASS_PREFIX=aws-vault` so the entries sit under their own prefix;
- `op-desktop` (the 1Password desktop app);
- `file`, an encrypted file, only when none of the above is available.

On a host you reach over SSH, the Identity Center sign-in uses the device-code flow: open the URL `aws-vault` prints in a browser on your own machine and enter the code there.

### Profiles in `~/.aws/config`

Each permission set gets two profiles: a `<name>-vault` profile that `aws-vault` signs in with, and a plain profile that every other tool (the AWS CLI, Terraform, SDKs) uses through `credential_process`:

```ini
[profile myproject-ro-vault]
sso_start_url  = https://<your-identity-center>.awsapps.com/start
sso_region     = <identity-center-region>
sso_account_id = <account-id>
sso_role_name  = ReadOnly
region         = <default-region>

[profile myproject-ro]
credential_process = aws-vault export --format=json myproject-ro-vault
region             = <default-region>

[profile myproject-admin-vault]
sso_start_url  = https://<your-identity-center>.awsapps.com/start
sso_region     = <identity-center-region>
sso_account_id = <account-id>
sso_role_name  = Admin
region         = <default-region>

[profile myproject-admin]
credential_process = aws-vault export --format=json myproject-admin-vault
region             = <default-region>
```

`~/.aws/credentials` stays absent or empty.

### Daily use

```bash
aws --profile myproject-ro sts get-caller-identity     # first call of the hour opens the browser for the Identity Center sign-in and MFA
AWS_PROFILE=myproject-admin terraform plan             # tools that read the AWS SDK config work the same way
aws-vault clear myproject-admin-vault                  # drop the cached admin session when you are done
```

Use the read-only profile by default and the administrator profile only for the change at hand.

## Agent access: a read-only wrapper

The agent never signs in and never reads `~/.aws`.
You export short-lived read-only credentials for it, into a per-project directory it can read but not write, and it calls AWS through a wrapper that uses only those.

```text
~/.config/agent-aws-ro/<project>/     # mode 700, outside every sandbox write grant
├── refresh       # you run it, in your own terminal; never the agent
├── aws-ro        # the agent runs it
├── config        # written by refresh: the one `sandbox` profile and its region
├── credentials   # written by refresh: temporary credentials, mode 600
└── expiration    # written by refresh
```

Create the directory once:

```bash
mkdir -p ~/.config/agent-aws-ro/myproject
chmod 700 ~/.config/agent-aws-ro ~/.config/agent-aws-ro/myproject
```

### `refresh`

`refresh` exports the credentials of one read-only profile, and refuses unless it can show that the profile is read-only:

- the caller is an assumed role, not an IAM user or a stored key;
- the role name says `read-only` and names nothing like `admin`, `fullaccess`, `poweruser` or `owner`;
- `iam:SimulatePrincipalPolicy` on the role allows none of a list of write and privilege-escalation actions (a role that cannot run the simulation is refused, which is why the read-only set needs `InspectOwnRole`);
- the credentials it gets carry a session token and an expiry, so they are temporary.

Save it as `~/.config/agent-aws-ro/<project>/refresh`, set `profile` to your read-only profile, and `chmod 700` it.
It needs the AWS CLI v2 and `jq`.

```sh
#!/bin/sh
# Run in your own terminal, never from an agent session. Exports short-lived
# credentials of one read-only profile for the aws-ro wrapper next to this file.
set -eu
profile=myproject-ro                    # the read-only profile in ~/.aws/config
d=$(cd "$(dirname "$0")" && pwd)
refuse() { echo "refusing $profile: $*" >&2; exit 1; }

arn=$(aws sts get-caller-identity --profile "$profile" --query Arn --output text)
case "$arn" in
    arn:aws*:sts::*:assumed-role/*) ;;
    *) refuse "$arn is not an assumed role" ;;
esac
role=$(printf '%s' "$arn" | cut -d/ -f2)

printf '%s' "$role" | grep -qiE 'read-?only' || refuse "role $role is not named read-only"
if printf '%s' "$role" | grep -qiE 'admin|fullaccess|poweruser|owner'; then
    refuse "role $role looks like full access"
fi

role_arn=$(aws iam get-role --profile "$profile" --role-name "$role" --query Role.Arn --output text) \
    || refuse "cannot read its own role; add the InspectOwnRole statement to the permission set"
decisions=$(aws iam simulate-principal-policy --profile "$profile" --policy-source-arn "$role_arn" \
    --action-names iam:CreateUser iam:CreateAccessKey iam:CreateRole iam:AttachRolePolicy \
        iam:PutRolePolicy iam:PassRole sts:AssumeRole s3:PutObject s3:DeleteObject \
        ec2:RunInstances ec2:AuthorizeSecurityGroupIngress lambda:UpdateFunctionCode \
    --query 'EvaluationResults[].EvalDecision' --output text) \
    || refuse "cannot simulate its own policy; add the InspectOwnRole statement to the permission set"
case "$decisions" in
    *allowed*) refuse "role $role is allowed a write action" ;;
esac

creds=$(aws configure export-credentials --profile "$profile" --format process)
token=$(printf '%s' "$creds" | jq -r '.SessionToken // empty')
expiration=$(printf '%s' "$creds" | jq -r '.Expiration // empty')
[ -n "$token" ] && [ -n "$expiration" ] || refuse "returned long-lived keys, not temporary credentials"
case "$expiration" in
    *Z|*+00:00) ;;
    *) refuse "expiration $expiration is not in UTC" ;;
esac
region=$(aws configure get region --profile "$profile") || refuse "has no region"

umask 077
printf '[profile sandbox]\nregion = %s\n' "$region" > "$d/config.tmp"
printf '[sandbox]\naws_access_key_id = %s\naws_secret_access_key = %s\naws_session_token = %s\n' \
    "$(printf '%s' "$creds" | jq -r .AccessKeyId)" \
    "$(printf '%s' "$creds" | jq -r .SecretAccessKey)" \
    "$token" > "$d/credentials.tmp"
printf '%s\n' "$expiration" > "$d/expiration.tmp"
mv "$d/config.tmp" "$d/config"
mv "$d/credentials.tmp" "$d/credentials"
mv "$d/expiration.tmp" "$d/expiration"
echo "agent sessions now have read-only credentials for $arn until $expiration"
```

The simulation covers the role's identity policies only; a resource policy elsewhere in the account (a bucket policy, a key policy) that grants the role more is not seen.
Keep such grants off the read-only role.

### `aws-ro`

`aws-ro` runs the AWS CLI with nothing but the files `refresh` wrote: no `~/.aws`, no inherited AWS variables, and a config with only the `sandbox` profile, so `--profile` cannot reach another one.
Save it as `~/.config/agent-aws-ro/<project>/aws-ro` and `chmod 755` it.

```sh
#!/bin/sh
# The AWS CLI for agent sessions. Uses only the temporary read-only credentials
# that `refresh` exported next to this file.
d=$(cd "$(dirname "$0")" && pwd)
if ! exp=$(cut -c1-19 "$d/expiration" 2>/dev/null) || [ -z "$exp" ]; then
    echo "no AWS credentials for agent sessions: run $d/refresh in your own terminal" >&2
    exit 1
fi
now=$(date -u +%Y-%m-%dT%H:%M:%S)
if [ "$now" = "$exp" ] || [ "$(printf '%s\n%s\n' "$now" "$exp" | sort | tail -n 1)" = "$now" ]; then
    echo "AWS credentials for agent sessions expired at $exp: run $d/refresh in your own terminal" >&2
    exit 1
fi
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_SECURITY_TOKEN \
    AWS_PROFILE AWS_DEFAULT_PROFILE AWS_CONFIG_FILE AWS_SHARED_CREDENTIALS_FILE
export AWS_CONFIG_FILE="$d/config" AWS_SHARED_CREDENTIALS_FILE="$d/credentials" AWS_PROFILE=sandbox
exec aws "$@"
```

### Sandbox settings

The agent must be able to read the directory, run `aws-ro`, and reach the AWS endpoints it calls, and must not be able to write anything in the directory (or it could replace `refresh`, which you run outside the sandbox).
For Claude Code, in the project's `.claude/settings.local.json` (the paths are per machine, so they do not belong in the committed settings):

```jsonc
{
  "permissions": {
    "allow": ["Bash(/Users/<you>/.config/agent-aws-ro/<project>/aws-ro *)"],
    "deny":  ["Edit(~/.config/agent-aws-ro/**)"]
  },
  "sandbox": {
    "filesystem": {
      "allowRead": ["~/.config/agent-aws-ro/<project>/"]
      // never in allowWrite
    },
    "network": {
      // the endpoints of the services the agent reads, for example:
      "allowedDomains": ["sts.<region>.amazonaws.com", "ec2.<region>.amazonaws.com", "iam.amazonaws.com"]
    }
  }
}
```

The framework's `Bash(aws *)` deny stays: the agent calls `aws-ro`, never `aws`.
Other harnesses need the same three grants in their own policy format: read on the directory, no write on it, and the AWS hosts on the network allowlist.

### Each agent session

Run `~/.config/agent-aws-ro/<project>/refresh` in your own terminal when you start working, and again when the agent reports that the credentials expired.
The agent then calls, for example, `~/.config/agent-aws-ro/<project>/aws-ro ec2 describe-instances`.

What the agent can still do: read whatever the read-only set can read, for up to an hour after each `refresh`.
Keep the set's reads to what the agent's work needs, and run `refresh` only for sessions that need AWS.

## Relation to `vetted-op-cloud`

The repo-health cloud checks do not use any of the above: they read through [`vetted-op-cloud`](../../tools/vetted-ops/README.md#cloud-reads-through-vetted-op-cloud), with its own profile in `~/.config/apache-magpie/cloud/aws/`, set up as in [AWS: IAM Identity Center](../repo-health/cloud-login.md#aws-iam-identity-center).
That dispatcher accepts only an `sso` profile and refuses a credential process, so an `aws-vault` profile does not work there; the permission sets and MFA settings above serve both paths.
