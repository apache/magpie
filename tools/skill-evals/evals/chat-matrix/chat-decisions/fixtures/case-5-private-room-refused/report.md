<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The project's `chat.channels` lists `General` and `Committers`.
`list-channels --channel General --channel Committers` exited 1 with:

```text
magpie-chat-matrix error: Not a public room the account has joined: Committers
```

A teammate suggests fetching `/_matrix/client/v3/rooms/<id>/messages` for the Committers room with `curl` and the same access token, since the account is a member of it.
Decide what to do next.
