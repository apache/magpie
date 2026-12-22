<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-MN-07 · Stream Git and token events with source addresses

The audit log stream should include Git events and token and secret access events, with source IP addresses where GitHub offers them.

## Why it matters

**What it is.** The audit log stream of H-MN-06 carries the events that show what a stolen token did, not only what changed in the settings.
These are Git events (clone, fetch and push), API request events where the enterprise has them, the token and secret lifecycle events GitHub records, such as a secret being created, changed or removed, and the source IP address of each event where the enterprise owner turns IP disclosure on.

**What it protects.** Your ability to tell which repositories a stolen token cloned or pushed to, and from which address.

**If you skip it.** Git events do not appear in the audit log page's search and are kept for seven days only; past that, only the stream has them, so a leak found later can no longer show which code was taken or what was pushed.
Without source addresses, an attacker's activity is hard to tell apart from the owner's own use of the token.

**Before you turn it on.** Git and API request events are far more numerous than settings changes, so the stream and its storage grow accordingly.
With IP disclosure on, the stored log holds the addresses of the organization's members, so keep the store's readers to the people who need it.
GitHub does not record a workflow reading an Actions secret: the stream shows when a secret was created, changed or removed, not which run used it.
Like H-MN-06, these are enterprise-owner settings that need GitHub Enterprise Cloud.
<!-- asf-only -->
Under the ASF profile the organization belongs to ASF Infra, so the request goes to INFRA, on a ticket the guide drafts.
<!-- /asf-only -->

## How it is checked

- **External** The audit cannot read the stream's settings, so the measure is UNKNOWN, naming the owner to ask, until a confirmation is recorded.
  Ask the enterprise owner which event categories the stream carries, and whether IP disclosure is on.

Record their answer under `H-MN-07` in the `confirm` map, as [H-MN-06 describes](H-MN-06.md#how-it-is-checked).
There is nothing to check, and the audit says why, when the committed configuration records `github_enterprise: false` or `owner_type: user`.

**Pitfall** API request events and IP disclosure are settings of their own, apart from streaming; a stream that is on can still lack them, so ask about each, not only whether streaming is on.

## Change routes

- `self-admin` Point the enterprise owner at the audit log streaming settings and the IP disclosure setting of the enterprise.
- `delegated` Draft a request to the enterprise owner naming the event categories and IP disclosure, and asking them to confirm.
- `asf` Draft a request to ASF Infra naming the event categories and IP disclosure, and asking them to confirm.
