<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

<!-- START doctoc generated TOC please keep comment here to allow auto update -->
<!-- DON'T EDIT THIS SECTION, INSTEAD RE-RUN doctoc TO UPDATE -->
**Table of Contents**  *generated with [DocToc](https://github.com/thlorenz/doctoc)*

- [Set up your AWS access for use with Magpie](#set-up-your-aws-access-for-use-with-magpie)
  - [1. Get an account](#1-get-an-account)
  - [2. Use the console](#2-use-the-console)
  - [3. Command line on macOS](#3-command-line-on-macos)
    - [Install](#install)
    - [A keychain of its own](#a-keychain-of-its-own)
    - [Profiles in `~/.aws/config`](#profiles-in-awsconfig)
    - [Daily use](#daily-use)
  - [4. Command line on Linux](#4-command-line-on-linux)
    - [Install](#install-1)
    - [Choose a keychain backend](#choose-a-keychain-backend)
    - [MFA on Linux](#mfa-on-linux)
    - [Hosts you reach over SSH](#hosts-you-reach-over-ssh)
  - [5. AWS from a Magpie agent session](#5-aws-from-a-magpie-agent-session)
  - [6. Do not](#6-do-not)
  - [7. Troubleshooting](#7-troubleshooting)

<!-- END doctoc generated TOC please keep comment here to allow auto update -->

<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Set up your AWS access for use with Magpie

This page is for a maintainer who has just been given access to a project's AWS account through IAM Identity Center and wants to use it safely, both in their own terminal and from Magpie agent sessions.
It walks through the setup from the invitation email to the first read-only call an agent makes.
The administrator's half (enabling Identity Center, the permission sets, retiring IAM users, and the full `refresh` and `aws-ro` scripts) is in [AWS account access through IAM Identity Center](aws-identity-center-access.md).

What you end up with:

- You sign in at the project's Identity Center access portal with your password and **MFA**, every time: a passkey (Touch ID on macOS, Windows Hello), a hardware security key, or an authenticator app (TOTP).
- The credentials you get last **one hour**. On the command line, [`aws-vault`](https://github.com/ByteNess/aws-vault) keeps them in your operating system's keychain, never in plain files under `~/.aws`.
- You use the **read-only** permission set by default, and the administrator set only for the change at hand.
- A Magpie agent session never signs in and never reads `~/.aws`. When it needs AWS, you export short-lived read-only credentials for it in your own terminal, and it calls AWS through a wrapper that can use only those.

Your project's administrator gives you four values; the examples below use placeholders for them:

| Value | Placeholder |
|---|---|
| Access portal URL | `https://<your-identity-center>.awsapps.com/start` |
| Identity Center region | `<identity-center-region>` |
| Account ID | `<account-id>` |
| Region of the project's resources | `<default-region>` |

Profile names below use `myproject`; replace it with a short name for your project.

## 1. Get an account

1. Ask your project's administrators for access (for an ASF project, on its private list), and say which permission set you need: the read-only one, unless you will change infrastructure.
2. You receive an email from AWS, "Invitation to join AWS IAM Identity Center". Accept it within 7 days and choose a password.
3. At the first sign-in you are asked to register an MFA device. Any of these works:
   - **Passkey or built-in authenticator**: Touch ID on macOS (in Safari or Chrome), Windows Hello, or a passkey on your phone.
   - **Security key**: a FIDO2 key such as a YubiKey. Works on every operating system and browser.
   - **Authenticator app (TOTP)**: 1Password, Bitwarden, Google Authenticator, Aegis, or similar.
4. Register a **second** device as a backup: in the portal, open the menu at the top right, then **MFA devices → Register device**. If you lose your only device, an administrator has to reset your MFA before you can sign in again.

## 2. Use the console

Open the access portal, sign in with your password and MFA, expand the account, and click **Management console** next to the permission set.
Once `aws-vault` is set up (below), `aws-vault login myproject-ro-vault` opens the console signed in with the read-only set.
Console sessions end after an hour.

## 3. Command line on macOS

### Install

```bash
brew install awscli aws-vault
```

The original `99designs/aws-vault` is no longer maintained; Homebrew installs the maintained fork, [`ByteNess/aws-vault`](https://github.com/ByteNess/aws-vault).
Use version 7 or later, which supports Identity Center.

### A keychain of its own

`aws-vault` keeps the Identity Center token and the role credentials in a macOS keychain.
Give it a dedicated keychain, with its own password, that locks itself, rather than your login keychain, which stays unlocked all day.
In `~/.zshrc`:

```bash
export AWS_VAULT_BACKEND=keychain
export AWS_VAULT_KEYCHAIN_NAME=aws-vault
export AWS_VAULT_PROMPT=osascript   # a dialog, which also works when aws-vault runs from credential_process
```

Create the keychain and make it lock after 15 minutes of inactivity and on sleep:

```bash
security create-keychain ~/Library/Keychains/aws-vault.keychain-db
security set-keychain-settings -l -u -t 900 ~/Library/Keychains/aws-vault.keychain-db
```

Choose a password different from your login password; macOS asks for it whenever the keychain is locked.
In the keychain's access dialogs, do not tick **Always Allow** for any other application.

### Profiles in `~/.aws/config`

Each permission set gets two profiles: a `-vault` profile that `aws-vault` signs in with, and a plain profile that every other tool (the AWS CLI, Terraform, SDKs) uses through `credential_process`:

```ini
[profile myproject-ro-vault]
sso_start_url  = https://<your-identity-center>.awsapps.com/start
sso_region     = <identity-center-region>
sso_account_id = <account-id>
sso_role_name  = <ReadOnlySetName>
region         = <default-region>

[profile myproject-ro]
credential_process = aws-vault export --format=json myproject-ro-vault
region             = <default-region>

[profile myproject-admin-vault]
sso_start_url  = https://<your-identity-center>.awsapps.com/start
sso_region     = <identity-center-region>
sso_account_id = <account-id>
sso_role_name  = <AdminSetName>
region         = <default-region>

[profile myproject-admin]
credential_process = aws-vault export --format=json myproject-admin-vault
region             = <default-region>
```

There are no access keys and no `mfa_serial`: MFA happens in the browser when you sign in to the portal.
`~/.aws/credentials` stays absent or empty.

### Daily use

```bash
aws-vault exec myproject-ro-vault -- aws sts get-caller-identity
aws --profile myproject-ro ec2 describe-instances      # through credential_process
AWS_PROFILE=myproject-admin terraform plan             # tools that read the AWS SDK config work the same way
aws-vault login myproject-ro-vault                     # the console
aws-vault list                                         # the sessions aws-vault holds
aws-vault clear myproject-admin-vault                  # drop the administrator session when you are done
```

The first command of the day opens the portal in your browser: sign in, confirm with Touch ID, your security key or a TOTP code, and allow the `aws-vault` request.
For the next hours, `aws-vault` issues new one-hour credentials without the browser, as long as its keychain is unlocked.

Check that it works: `aws-vault exec myproject-ro-vault -- aws sts get-caller-identity` shows `assumed-role/AWSReservedSSO_<ReadOnlySetName>_.../<your user>`.

Check that nothing was written to disk: `ls ~/.aws/sso/cache ~/.aws/cli/cache`.
The first should not exist; the second may hold only `session.db`, the CLI's anonymous session IDs, with no credentials.

## 4. Command line on Linux

The profiles and commands are the same as on macOS.
What differs is where `aws-vault` keeps its secrets, how it asks for a password, and which MFA methods the browser offers.

### Install

- The AWS CLI v2: your distribution's package, or the [AWS installer](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html).
- `aws-vault`: the release binary from [ByteNess/aws-vault releases](https://github.com/ByteNess/aws-vault/releases), checked against the published SHA-256 checksums, or your distribution's package if it is version 7 or later.

### Choose a keychain backend

Set `AWS_VAULT_BACKEND` in your shell profile to one of these, in this order of preference:

| Backend | Uses | Notes |
|---|---|---|
| `secret-service` | GNOME Keyring, KWallet 5.97 or later, or KeePassXC, through D-Bus | Best on a desktop. Keep the credentials in a collection of their own, with its own password: `export AWS_VAULT_SECRET_SERVICE_COLLECTION_NAME=aws-vault`. Make it lock when idle (KeePassXC: lock after a timeout; GNOME: lock with the screen). |
| `kwallet` | KDE Wallet directly | On KDE, when KWallet's Secret Service integration is off. |
| `op-desktop` | the 1Password desktop app | If you already use 1Password; it unlocks with your 1Password authentication. |
| `pass` | `pass`, the GPG password store | Good on servers and with a YubiKey: the GPG key can live on the key, with a touch for each decryption. Set `export AWS_VAULT_PASS_PREFIX=aws-vault`, and `default-cache-ttl 900` in `~/.gnupg/gpg-agent.conf` so the key is not cached for long. |
| `file` | an encrypted file under `~/.awsvault/keys` | Last resort, for a host with no keyring. It asks for the passphrase each time; never put `AWS_VAULT_FILE_PASSPHRASE` in a file or a profile. |

For example, with GNOME Keyring or KeePassXC, in `~/.zshrc` or `~/.bashrc`:

```bash
export AWS_VAULT_BACKEND=secret-service
export AWS_VAULT_SECRET_SERVICE_COLLECTION_NAME=aws-vault
export AWS_VAULT_PROMPT=zenity      # kdialog on KDE; terminal if you only ever use aws-vault exec
```

`AWS_VAULT_PROMPT` matters when `aws-vault` runs from `credential_process`, where it has no terminal to ask in: use `zenity` or `kdialog` there.

### MFA on Linux

- **Security key**: works in Chrome, Chromium and Firefox. You may need the udev rules for your key; on most distributions the `libfido2` or `yubikey-manager` package installs them.
- **Phone as a passkey**: Chrome on Linux can use a passkey on your phone through a QR code ("use a phone or tablet"), which needs Bluetooth on the computer.
- **Authenticator app (TOTP)**: always works.
- Linux has no built-in equivalent of Touch ID. A passkey registered with Touch ID on a Mac works on Linux only through the phone QR flow, if it is synced to your phone. Register a security key or TOTP as well.

### Hosts you reach over SSH

When `aws-vault` runs over SSH, or with `--device-code` or `AWS_VAULT_DEVICE_CODE=true`, it uses the device-code flow: it prints a URL and a code.
Open the URL in a browser on your own machine, sign in, enter the code and approve, and the command on the remote host continues.
Use the `pass` or `file` backend there.

## 5. AWS from a Magpie agent session

Magpie's [secure agent setup](secure-agent-setup.md) denies agent sessions a direct `aws` call and any read of `~/.aws`, so nothing above is reachable from an agent, not even with your keychain unlocked.
When a session needs to read the account (to look at instances, quotas, logs or costs while investigating a CI problem, for example), you give it a narrow way back in:

1. **Once**, set up the per-project directory `~/.config/agent-aws-ro/<project>/` with the `refresh` and `aws-ro` scripts, and the sandbox settings that let the agent read that directory but never write it.
   The scripts and settings are in [Agent access: a read-only wrapper](aws-identity-center-access.md#agent-access-a-read-only-wrapper).
   In `refresh`, set `profile=myproject-ro`.
2. **When you start a session that needs AWS**, run `refresh` in your own terminal, never from the agent:

   ```bash
   ~/.config/agent-aws-ro/<project>/refresh
   ```

   It signs in through `aws-vault` (so you may see the browser and Touch ID prompt), refuses unless the role is read-only and cannot run any of a list of write and privilege-escalation actions, and writes temporary credentials for that role next to the wrapper.
3. **The agent** then calls the wrapper instead of `aws`:

   ```bash
   ~/.config/agent-aws-ro/<project>/aws-ro ec2 describe-instances
   ```

   The wrapper ignores `~/.aws` and every inherited AWS variable, and its config has a single profile, so `--profile` cannot reach your administrator set.
4. **When the credentials expire**, after at most an hour, the wrapper says so and the agent asks you to run `refresh` again.

What this gives the agent, and what it does not:

- It can read what the read-only permission set can read, for up to an hour after each `refresh`. Keep the set's reads to what the work needs; the administrator page explains why the AWS managed `ReadOnlyAccess` policy can still read data.
- It never holds the Identity Center token, your administrator credentials, or a way to get new credentials on its own.
- It cannot change the wrapper or `refresh`: the directory is outside every sandbox write grant, and the settings deny edits to it.
- Every other action still goes through the confirmation you give in the session, and the operations your project has approved for Magpie run through its vetted operations, not through AWS credentials.

Magpie's repo-health cloud checks use a separate, single sign-on login path; see [Single sign-on access for the cloud CLIs](../repo-health/cloud-login.md).

## 6. Do not

- Do not run `aws sso login` or `aws configure sso` for these profiles: they write the single sign-on token in plain text under `~/.aws/sso/cache/`.
- Do not create IAM users or access keys, and do not copy the access keys shown in the portal into files or environment variables.
- Do not use the administrator set for reading; switch to it for the change you are making, then `aws-vault clear` it.
- Do not run `refresh` from an agent session, give the agent a path into `~/.aws`, or add the agent directory to a sandbox write grant.

## 7. Troubleshooting

- **"open /dev/tty: device not configured", or no prompt appears**: `aws-vault` needs a dialog prompt when it runs without a terminal, for example from `credential_process`. Set `AWS_VAULT_PROMPT=osascript` on macOS, or `zenity` or `kdialog` on Linux.
- **The browser does not offer Touch ID or my security key**: check that you registered that device in the portal under **MFA devices**. Safari and Chrome support Touch ID passkeys; otherwise use a security key or TOTP, or sign in with another browser by setting `AWS_VAULT_BROWSER`.
- **Lost MFA device**: sign in with your backup device, or ask an administrator to delete your MFA devices in Identity Center, so you can register a new one at the next sign-in.
- **AccessDenied**: check which role you have with `aws sts get-caller-identity`. The read-only set cannot change anything.
- **`refresh` refuses the profile**: read its message. "cannot read its own role" or "cannot simulate its own policy" means the read-only set lacks the `InspectOwnRole` statement; ask your administrator to add it, as described in [Identity Center: permission sets and MFA](aws-identity-center-access.md#identity-center-permission-sets-and-mfa).
- **The agent says the credentials expired**: run `refresh` again in your own terminal.
- **Start over**: `aws-vault clear`, sign out of the portal, and run the command again.
