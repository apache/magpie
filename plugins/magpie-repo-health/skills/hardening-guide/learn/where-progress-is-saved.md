<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Where your hardening progress is saved

The guide shows this page at your first pause, before it asks whether to add a reminder in your memory store.
It is shown only when the agent you use has a memory store that follows you to other machines.

## Where it can go

Your progress is always saved in the **state file**: `repo-health-state.json` in your personal Magpie settings for this checkout.
It is gitignored, readable only by you, and never leaves this machine.

You can also add a **pointer**: one short note in your agent's cross-machine memory store, which reminds you that a paused hardening session exists for this repository.
The pointer is only a reminder; the state file still holds the session.

## What each can and cannot do

| | State file | Pointer in a memory store |
|---|---|---|
| Works in every agent harness | Yes | No: only where the harness has a cross-machine memory store |
| Leaves this machine | Never | Yes: it is written to the store's servers |
| Holds the whole session (your learning choice, repository kind, plan, progress) | Yes | No: it names no measure, result or plan |
| Lets the guide resume where you stopped | Yes, and the guide re-checks the repository first | No: it tells you to open this checkout and run the guide |
| Reminds you on another machine or in another clone | No: it serves this checkout only | Yes |
| Reveals anything about the repository | Only to people with access to this machine | The repository's name, that its hardening is not finished, and when it was paused |

Neither lets another maintainer resume your session.
Each maintainer has their own state file and their own memory store; the team's shared record is the repository itself and the pull requests the guide drafts.

## Why the pointer holds so little

The plan lists the weaknesses that are not fixed yet.
That is exactly what an attacker would want to read, so it stays on this machine.
The pointer says only that a paused hardening guide exists for this repository, when it was paused, and to run the guide in that checkout to resume.

When you finish or discard the session, the guide updates or removes the pointer.

## The question

Do you want the guide to add the pointer when you pause?

- **Yes, add the pointer:** you are reminded on other machines and clones; the repository's name and "hardening unfinished" go to the memory store.
- **No, state file only:** nothing leaves this machine; you are reminded only when you run the guide in this checkout.

The guide saves your answer and does not ask again.
You can change it at any later pause.
