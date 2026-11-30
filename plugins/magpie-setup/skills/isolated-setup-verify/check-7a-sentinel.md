<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Check 7a — the sentinel

Read from [`SKILL.md` → The checks](SKILL.md#the-checks), check 7a, when check 1 found `denyRead` covering `~/`, or no credential candidate is visible to prove the denial.

     When check 1 found `denyRead` covering `~/`, prove the denial with a sentinel: a file under `~/` known to exist on the host (such as the shell rc check 4 read) that no `allowRead` entry covers.
     A sandboxed `test -r <sentinel>` that fails proves the denial: ✓ (use `-r`, not `-e`: under zsh on macOS Seatbelt, `test -e ~/.zshrc` can return 0 although `stat` is denied).
     Apply the `/dev/null` placeholder exception to the sentinel as well: if `stat` shows `character special file 1,3`, the sandbox replaced it and that counts as denied.
     A sentinel that is readable and not such a placeholder means `denyRead` is not in effect: ✗.
     Only with no sentinel available is 7a **inconclusive**: ask the user to `ls` the candidates from their own terminal, and report ✓ once one exists there that the sandbox cannot see.
