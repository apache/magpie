#!/bin/bash -p
# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
# gpg-touch-overlay.sh — Claude Code PreToolUse/PostToolUse hook (Bash matcher).
#
# Shows a window while gpg blocks waiting for a touch on a hardware
# signing key (YubiKey, Nitrokey, any OpenPGP card).
#
# A key whose signature slot has a touch policy of `on` or `cached`
# (`ykman openpgp info`) needs a physical touch for every signature; one
# whose signature and authentication slots are both `off` never does, and
# then nothing is armed at all (see `touch_may_be_needed`). gpg
# puts a pinentry window on screen for the *PIN* and nothing at all for
# the *touch* — it simply blocks, and `git commit` sits there until the
# key is touched or gpg gives up with "signing failed: Timeout". There is
# nothing to distinguish it from a hung command.
#
# Two commands reach that key and both are watched: gpg itself, and the
# `ssh-keygen -Y sign` git runs when it is configured with
# `gpg.format=ssh` — that one signs over gpg-agent's ssh socket and
# starts no gpg at all.
#
# The key's *authentication* slot can carry a touch policy of its own,
# and then every ssh transport — `git pull`, `fetch`, `push`, `clone`
# over an ssh remote — waits for a touch before a byte moves. That wait
# has no process name to match: the ssh git spawns looks the same
# blocked on the key as it does busy transferring for a minute. What it
# does have is an open connection to the agent's socket. ssh opens one,
# sends the sign request, and closes it as soon as the answer is back;
# while a transfer runs there is none. The kernel lists the agent's end
# of every such connection under the socket's path, so the watcher
# counts those rows against the number it saw when the watch began.
#
# This is the other half of the hardware-key rule in AGENTS.md
# ("Commit and PR conventions"). That rule has the agent probe the PIN
# cache and warn *before* committing; gpg-agent's `keyinfo` reports the
# PIN cache only, so a key with a warm PIN and a cold touch still blocks
# with no prompt at all. This covers that case from the other side, at
# the moment gpg is actually waiting.
#
# The window itself is GTK on Linux (zenity where PyGObject is missing)
# and Tk on macOS, which has neither — see the two window scripts next to
# this one.
#
#   arm     PreToolUse  — a git command that might sign is about to run;
#                         start a watcher that shows the window if and
#                         when signing actually blocks.
#   disarm  PostToolUse — the command is done; tear the watcher down.
#                         A command that went to the background is not
#                         done: its watcher stays for BACKGROUND_WAIT.
#   wrap    git config  — not a hook at all: git runs this *as* its
#                         signing program (`gpg.ssh.program`,
#                         `gpg.program`) or its ssh command
#                         (`core.sshCommand`), and it runs the real one
#                         with a watcher alive for exactly that long.
#                         What covers a commit or push made from a
#                         terminal, where no hook of the agent's runs.
#
# Each of those is a *signing context*, and a context owns its watcher:
# one command of an agent session, keyed by the session and tool-call ids
# both of its hooks carry, and a wrapped git, keyed by the wrapper's own
# pid. The session alone is not enough: an agent runs Bash calls in
# parallel, and each one that ends disarms. A context may take down
# the watcher it started and no other. That ownership is the whole point
# of the registry under `owners/`: two sessions signing at once, or a
# terminal git signing beside one, used to share a single pid file, and
# sharing it meant either could kill a watcher it did not start (a touch
# that blocks with no window) or overwrite the only record of one (a
# window that nothing is left to close). A context whose owner process
# is gone is swept by the next one to arm, so a session that crashed
# without disarming costs nothing rather than a window that stays up
# until MAX_WAIT.
#
# What stays shared is the window, because one touch should draw one
# window however many watchers can see it. It is leased, not owned:
# whichever watcher creates the lock directory first shows it, and the
# lease is reclaimed if that watcher dies holding it.
#
# The watcher, not the hook, decides whether anything is shown. Where
# scdaemon logs its requests (`scd_log`), the card says so exactly: a
# signature, authentication or decryption request it holds past its PIN.
# Otherwise it infers that from what it can see:
#
#   * `pgrep -u <me> -x gpg` — one of this user's gpg processes is in
#     flight, and its command line signs (`signing_pids`): a gpg that
#     verifies, lists keys or reads the card never reaches the key, and
#     neither does an ssh-keygen that is not `-Y sign`. Matching on the
#     exact process name matters: `pgrep -f` would match the hook's own
#     command line and report a signature that is not happening.
#   * the agent socket has more connections than it had at arm time —
#     ssh, or `ssh-keygen -Y sign`, has a request out to the agent and
#     is waiting on the key's answer. See above.
#   * `pgrep -x 'pinentry.*'` — pinentry is up, so the PIN is being asked
#     for. The window stays hidden then; two dialogs competing for focus
#     would make the PIN impossible to type.
#   * SHOW_DELAY — a signature with a still-cached touch finishes in well
#     under a second. Nothing is shown until gpg has blocked for longer
#     than that, so ordinary commits stay silent.
#
# So arming is cheap and deliberately over-broad: it costs one background
# process that disarm tears down when the command ends. The watcher lives
# for the whole command, not for one signature: a rebase signs every
# commit it replays, and a hook may run a look-alike before git signs at
# all — a test suite that starts a process named ssh-keygen, say. A
# watcher that left with the first one would be gone when the real
# signature blocked.
#
# Dismissing the window (Esc, or a click) is honoured — it is a prompt, not
# a trap, and gpg keeps waiting either way. It is not re-shown for the
# same signature, by the watcher that drew it or by any other: the
# dismissal is recorded where every watcher can see it. It answers that
# signature only: the marker names the signer processes it was made for,
# and stops counting when one of them ends or a signer it does not name
# starts, so the next signature asks again -- a rebase's next commit too,
# however soon its signer starts -- even while other sessions stay armed.
# No dismissal lasts past DISMISS_TTL_MIN (see dismissal_holds).
#
# A window that closes without being answered is not a dismissal: one
# that lost the keyboard to another application (the window exits with
# OVERLAY_UNANSWERED), one that could not be drawn, or one that crashed.
# It is shown again after RESHOW_DELAY seconds while the signature still
# blocks; otherwise a stray click on the terminal, or a missing toolkit,
# would leave every later touch waiting with nothing on screen.

# macOS runs this with bash 3.2, which writes every here-document and
# here-string to a file in /tmp, where a sandboxed wrapper may not write. So
# there are none below.

set -uo pipefail
# The script's own commands come from the system and package-manager
# directories only, whatever PATH the session has. `wrap` finds the program it
# runs on the caller's PATH, and hands that PATH on to it.
USER_PATH=$PATH
PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/run/current-system/sw/bin
export PATH
# The directory this was started in: hooks and watchers move to the state
# folder (see _enter_state).
START_DIR=$PWD
readonly USER_PATH START_DIR

SELF="$(readlink -f "${BASH_SOURCE[0]}")"
readonly SELF
readonly OVERLAY_WINDOW="${SELF%/*}/gpg-touch-overlay-window.py"
readonly OVERLAY_WINDOW_MACOS="${SELF%/*}/gpg-touch-overlay-window-macos.py"

PLATFORM="$(uname -s)"
readonly PLATFORM

readonly TITLE="Touch your security key"
readonly BODY="<b>Your security key is waiting for a touch.</b>

Touch the key's contact now — the git command is blocked until you do.
This window closes by itself once the touch registers."

readonly SHOW_DELAY=8     # polls a signature must block before showing (0.2s each)
readonly RESHOW_DELAY=3   # seconds before a window that closed unanswered is shown again
# Exit status of a window that closed without being answered. Kept in step
# with UNANSWERED in gpg-touch-overlay-window-macos.py; 0 is a dismissal.
readonly OVERLAY_UNANSWERED=3
readonly DISMISS_TTL_MIN=1  # minutes a dismissal holds at most
# Seconds the watcher may live, whatever happens. The environment variable
# is a test seam.
if [[ ${MAGPIE_GPG_TOUCH_MAX_WAIT:-} =~ ^[0-9]+$ ]]; then
    readonly MAX_WAIT=$MAGPIE_GPG_TOUCH_MAX_WAIT
else
    readonly MAX_WAIT=600
fi
readonly POLL=0.2
# Seconds a hook's watcher waits for its registration to appear.
readonly REGISTER_WAIT=10
# Seconds a command in the background stays watched after its launch. Long
# enough for a fetch or a push to connect, short because nothing says when
# the command ends, and until then any signature raises the window.
# The environment variable is a test seam.
if [[ ${MAGPIE_GPG_TOUCH_BACKGROUND_WAIT:-} =~ ^[0-9]+$ ]]; then
    readonly BACKGROUND_WAIT=$MAGPIE_GPG_TOUCH_BACKGROUND_WAIT
else
    readonly BACKGROUND_WAIT=120
fi

# Where the owners registry, the window lease and the watcher's pid and
# log files live. `XDG_RUNTIME_DIR` is the right home and is what Linux
# provides: per-user, 0700, tmpfs-backed, cleared at logout.
#
# macOS sets no `XDG_RUNTIME_DIR`, and the fallback used to be `/tmp`,
# which is wrong twice over. It is world-writable, so another local user
# can pre-create the directory and sit on the pid files and the lock the
# window is leased through. And it is outside the write set of the
# sandbox the framework ships, so a signed commit from a sandboxed agent
# dies at `watcher.pid: Operation not permitted` before the watcher ever
# starts -- no window, no touch, and gpg-agent refuses the signature.
#
# `$TMPDIR` is not the answer despite being per-user and writable: it
# differs between the signing contexts that have to find each other. The
# agent's hooks see the harness's scratch dir, a terminal `git` sees the
# login one. Two contexts computing two runtime dirs cannot share an
# owners registry or a window lease, which is the whole design. The
# cache directory is stable for a user whatever spawned the process, and
# everything kept here is regenerable -- pid files swept by the next arm,
# a lock reclaimed when its holder dies.
if [[ -n ${XDG_RUNTIME_DIR:-} ]]; then
    RUNTIME_DIR="$XDG_RUNTIME_DIR/magpie-gpg-touch"
else
    RUNTIME_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/magpie-gpg-touch"
fi

# What it holds, each named relative to it:
#
# owners/        One registration per signing context, never one pid file for
#                all of them. Two agent sessions sign at the same time often
#                enough, and a terminal git signs beside them, and a single
#                shared file gave every one of them the power to kill a watcher
#                it did not start: whoever disarmed first took down whatever was
#                in the file, and two arms that raced both wrote to it, so the
#                loser's watcher became unreachable and ran on with its window
#                up. A file per owner removes the sharing, so the question "is
#                this mine to kill?" always has an answer.
# context/       What the window says the touch is *for*: one file per owner,
#                keyed by the same id as its registration, holding the working
#                directory on the first line and the command on the second. A
#                separate directory rather than a suffix inside `owners/`,
#                because `_sweep_owners` reads every entry there as a
#                registration -- a `s-abc.ctx` sitting beside `s-abc` would be
#                parsed as one, fail, and be swept away on the next arm. Keying
#                by owner id is what makes the ride-along case work: an arm that
#                finds its session already watched writes the file anyway and
#                returns, and the running watcher -- which holds the id, not the
#                text -- shows the newer command the next time it raises the
#                window.
# window.lock/   The lease on the window, the one thing that must stay single
#                across owners (see _lease_acquire).
# dismissed      The signers of the last window the operator dismissed.
# touch-policy   The card's last answer to "does signing or authenticating need
#                a touch?", `on` or `off`. A touch policy changes only when
#                someone runs `ykman openpgp keys set-touch`, and every git
#                command that can reach the key arms, so asking the card on each
#                of them would add its round trip to every push for nothing. The
#                two answers are not equally safe to keep: a stale `on` costs a
#                spare window, a stale `off` a signature that blocks with
#                nothing on screen until gpg-agent gives up. So `on` is kept for
#                TOUCH_POLICY_TTL_MIN minutes and `off` is asked again every
#                time.
# watcher.log    The debug log (see _open_log).
readonly TOUCH_POLICY_TTL_MIN=10

# ------------------------------------------------------ state folder ---

# Sandboxed commands write the state folder too: a wrapper inside the sandbox
# and a hook outside it have to find each other there. So nothing in it is
# trusted, and any name in it may stand for something else a moment after it was
# looked at. Hence:
#
#   * A change is made only from inside the folder it is made in, by a `./name`.
#     The process goes there first and then asks the kernel where it is; from
#     then on, another folder or a link put in place of the path changes
#     nothing. The folder that holds the state folder is the user's own.
#   * Files are created exclusively under a temporary name and renamed into
#     place, never opened for writing by a name that may exist.
#   * A file is read from inside its folder too, and opened once, in a way that
#     follows no link and waits for no pipe (_file_text). A check before that
#     only saves the work. No redirection names a file in here: the shell's own
#     open follows links and waits.
#   * What is read is checked for its form before it is used, and decides
#     nothing but which window is shown, which files in here go, and which pids
#     are looked at: a process is signalled only after `ps` showed it to be this
#     script's own watcher (_kill_watcher).
#   * However much is in it, a hook looks at a fixed number of entries and
#     removes a fixed number, in one process, and leaves the rest to the next.
readonly FOLDER_NAMES_MAX=3000   # names of a folder read at a time
readonly FOLDER_REMOVE_MAX=300   # names of a folder removed at a time
readonly OWNERS_MAX=500          # registrations kept; what is over is removed
readonly OWNERS_MAX_SLOW=50      # the same without perl, at a process for each
readonly LEASE_CHAIN_MAX=20      # takeovers of the window's lease in a row

# Go to the state folder, and stay there. With `create`, make it first. Fails,
# and the overlay then steps aside, when it is a link, not this user's, or not
# where it belongs. A second call has nothing left to do.
#
# /bin/pwd is a program and so answers from the kernel, where the builtin may
# repeat the path it was given.
STATE_AT=""
_enter_state() {
    [[ -n $STATE_AT ]] && return 0
    local parent=${RUNTIME_DIR%/*} at
    if [[ ${1:-} == create && ! -d $RUNTIME_DIR ]]; then
        [[ -d $parent ]] || mkdir -p -- "$parent" 2>/dev/null
        # Not `mkdir -m`: BSD's sets the mode in a second step, by name.
        (umask 077; mkdir -- "$RUNTIME_DIR") 2>/dev/null
    fi
    builtin cd -P -- "$RUNTIME_DIR" 2>/dev/null || return 1
    at="$(/bin/pwd -P 2>/dev/null)"
    if [[ ${at##*/} == "${RUNTIME_DIR##*/}" && .. -ef $parent && -O . ]]; then
        STATE_AT=$at
        _mend
        return 0
    fi
    builtin cd / || exit 1
    return 1
}

# Clear away what would keep the overlay from its folders for good: a link in
# place of one, a file in place of the registry, a folder of this user's that
# lacks a permission.
_mend() {
    local name
    for name in owners context window.lock; do
        if [[ -L ./$name || ( $name == owners && -e ./$name && ! -d ./$name ) ]]; then
            rm -f "./$name" 2>/dev/null
        elif [[ -d ./$name && -O ./$name && ! ( -r ./$name && -w ./$name && -x ./$name ) ]]; then
            _put_away "$name" || {
                [[ $PLATFORM == Darwin ]] && _swap_folder "$name"
            }
        fi
    done
}

# Darwin can refuse to rename a directory we cannot write, even within
# the same parent. Exchange it with a fresh directory instead. Never chmod
# the old name: it may already refer to something else.
_swap_folder() {
    local away="$1.released.$$.$RANDOM"
    /usr/bin/python3 -IS -c '
import ctypes, os, sys
name, away = map(os.fsencode, sys.argv[1:])
swap = ctypes.CDLL(None).renamex_np
swap.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
swap.restype = ctypes.c_int
RENAME_SWAP = 0x00000002
os.mkdir(away, 0o700)
if swap(name, away, RENAME_SWAP) != 0:
    os.rmdir(away)
    sys.exit(1)
' "./$1" "./$away" 2>/dev/null && _discard "$away"
}

# Make folder $1 of the state folder unless it is there.
_make_folder() { [[ -d ./$1 ]] || mkdir "./$1" 2>/dev/null; }

# Run the command in $2... inside folder $1 of the state folder, in a process
# of its own; fails without running it when that folder is not where it belongs.
_in_folder() (
    builtin cd -P -- "./$1" 2>/dev/null || exit 1
    [[ -n $STATE_AT && "$(/bin/pwd -P 2>/dev/null)" == "$STATE_AT/$1" && -O . ]] || exit 1
    shift
    "$@"
)

# Whether $1 can be the id of a context: what _owner_id and `wrap` make, and
# nothing that leads out of a folder.
_valid_id() { [[ $1 =~ ^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)?$ ]]; }

# Whether $1 is a file to read, and no link.
_plain_file() { [[ -f $1 && ! -L $1 && -r $1 ]]; }

# The helpers below each make one change, or one open, in the current folder,
# with a single system call on the name. BSD's mv and ln look at the new name
# first and act on it after that, and a name that changes in between leads them
# into the directory behind it. So on macOS, which always has perl, perl makes
# the call. Elsewhere a GNU option makes the tool take the name as it is, and
# perl stands in for a tool without the option.
_perl() { PERL5OPT="" PERL5LIB="" perl -e "$@" 2>/dev/null; }

# Rename $1 to $2, replacing a link there rather than moving into the directory
# it may lead to.
_rename() {
    [[ $PLATFORM != Darwin ]] && mv -f -T "./$1" "./$2" 2>/dev/null && return 0
    _perl 'rename $ARGV[0], $ARGV[1] or exit 1' "./$1" "./$2"
}

# Create the symbolic link $2 with text $1. Fails when there is a $2, whatever
# it is.
_new_link() {
    [[ $PLATFORM != Darwin ]] && ln -s -T "$1" "./$2" 2>/dev/null && return 0
    _perl 'symlink $ARGV[0], $ARGV[1] or exit 1' "$1" "./$2"
}

# Create file $1 with text $2. Fails when there is a $1, whatever it is. The
# shell's noclobber is no help: it still opens a pipe or a device.
_new_file() {
    [[ $PLATFORM != Darwin ]] &&
        printf '%s' "$2" | dd of="./$1" bs=65536 conv=excl 2>/dev/null && return 0
    printf '%s' "$2" | _perl 'use Fcntl;
        sysopen my $f, $ARGV[0], O_WRONLY | O_CREAT | O_EXCL or exit 1;
        while (<STDIN>) { print $f $_ or exit 1 }
        close $f or exit 1' "./$1"
}

# Remove the entries of the state folder in $@, a folder with the files in it.
# Not with `rm -r`: BSD's goes into a folder by its name after it looked at it,
# and empties whatever a link put there meanwhile leads to. A folder that holds
# more than FOLDER_REMOVE_MAX names, or a folder with something in it, stays.
_discard() {
    local entry
    for entry in "$@"; do
        if [[ -d ./$entry && ! -L ./$entry ]]; then
            rmdir "./$entry" 2>/dev/null && continue
            _in_folder "$entry" _empty 2>/dev/null
            rmdir "./$entry" 2>/dev/null
        else
            rm -f "./$entry" 2>/dev/null
        fi
    done
    return 0
}
_empty() {
    _perl 'opendir my $d, "." or exit 1;
        my @names;
        while (@names < $ARGV[0] && defined(my $name = readdir $d)) {
            push @names, "./$name" unless $name =~ /^\.\.?\z/;
        }
        unlink $_ or rmdir $_ for @names;
        exit 0' "$FOLDER_REMOVE_MAX" && return 0
    find . ! -name . -prune ! -type d -exec rm -f {} +
}

# Take entry $1 of the state folder out of the way in one step, and then
# discard it. What cannot be discarded at once is left under the other name.
_put_away() {
    local away="$1.released.$$.$RANDOM"
    _rename "$1" "$away" && _discard "$away"
}

# Print the start of file $1, as much as any file in here holds. Fails when
# what the name stands for as it is opened is no regular file, or one that has
# another name too. dd, for a system without perl, cannot tell the last.
_file_text() {
    _perl 'use Fcntl;
        sysopen my $f, $ARGV[0], O_RDONLY | O_NOFOLLOW | O_NONBLOCK or exit 3;
        -f $f && (stat _)[3] == 1 && defined sysread $f, my $text, 65536 or exit 3;
        print $text' "./$1"
    case $? in 0) return 0 ;; 3) return 1 ;; esac
    dd if="./$1" bs=65536 count=1 iflag=nofollow,nonblock 2>/dev/null
}

# Make line $2 the content of file $1 in the current folder, in one step: a
# reader never sees half of it.
_put() {
    local tmp=".$1.$$.$RANDOM"
    _new_file "$tmp" "$2"$'\n' && _rename "$tmp" "$1" && return 0
    rm -f "./$tmp" 2>/dev/null
    return 1
}

# Remove the files named in $2... from folder $1.
_remove_from() {
    local folder=$1 name
    local -a files=()
    shift
    for name in "$@"; do
        [[ -e ./$folder/$name || -L ./$folder/$name ]] && files+=("./$name")
    done
    (( ${#files[@]} )) || return 0
    _in_folder "$folder" rm -f -- "${files[@]}" 2>/dev/null
}

# Start this script over as mode $1, with its output in a new debug log, or
# stay with it going nowhere. The log has to be opened by something that never
# opens what is already there, and handed on: the shell cannot (see _new_file).
# Whatever is started then inherits the open file, so their lines follow each
# other in it.
_open_log() {
    local perl
    exec >/dev/null 2>&1
    perl="$(command -v perl)" || return 0
    rm -f ./watcher.log
    export MAGPIE_GPG_TOUCH_LOG=open MAGPIE_GPG_TOUCH_STARTED_IN="${MAGPIE_GPG_TOUCH_STARTED_IN:-$START_DIR}"
    export PERL5OPT="" PERL5LIB="" PATH=$USER_PATH
    exec "$perl" -e 'use Fcntl; if (sysopen my $f, "./watcher.log", O_WRONLY | O_CREAT | O_EXCL) { open STDOUT, ">&", $f; open STDERR, ">&", $f } exec @ARGV' "$SELF" "$1"
}

# ---------------------------------------------------- command lookup ---

# The resolved path of directory $1, or $1 itself when it cannot be read.
_real_dir() {
    local dir
    dir="$( (builtin cd -P -- "$1" 2>/dev/null && builtin pwd -P) || printf '%s' "$1" )"
    # bash keeps exactly two leading slashes, which a text comparison misses.
    if [[ $dir == //* ]]; then
        dir="/${dir#"${dir%%[!/]*}"}"
    fi
    printf '%s\n' "$dir"
}

# The resolved directories a sandboxed session may write, one per line: where
# this script runs, the session's project and the watched command's directory,
# each with the directories above it, which may be a checkout, apart from home
# and its parents and the system's install locations; temporary directories;
# the cache. The rule is _agent_iso_writable_dirs' in agent-iso.sh; this
# script is installed on its own, so it holds its own copy.
_session_dirs() {
    local dir up home
    home="$(_real_dir "${HOME%/}/")"
    for dir in "$START_DIR" "${MAGPIE_GPG_TOUCH_STARTED_IN:-}" "${CLAUDE_PROJECT_DIR:-}" "${MAGPIE_GPG_TOUCH_CWD:-}"; do
        [[ $dir == /?* ]] || continue
        up="$(_real_dir "$dir")"
        [[ $up == / ]] || printf '%s\n' "$up"
        while up=${up%/*}; [[ -n $up ]]; do
            case $up in
                "$home"|/usr|/usr/local|/opt|/opt/homebrew|/opt/local|/nix|/nix/store|/bin|/sbin|/Library|/System|/Applications) ;;
                *) [[ $home == "$up"/* ]] || printf '%s\n' "$up" ;;
            esac
        done
    done
    for dir in "${TMPDIR:-/tmp}" /tmp /private/tmp /var/tmp /private/var/tmp /var/folders /private/var/folders "${HOME%/}/.cache" "${XDG_CACHE_HOME:-}"; do
        dir=${dir%/}
        [[ -n $dir ]] && _real_dir "$dir"
    done
}

# Whether path $1 is one of the directories in $2, one per line, or under one.
_under_any() {
    local dir rest=$2$'\n'
    while [[ -n $rest ]]; do
        dir=${rest%%$'\n'*}
        rest=${rest#*$'\n'}
        [[ -n $dir && ( $1 == "$dir" || $1 == "$dir"/* ) ]] && return 0
    done
    return 1
}

# The first $1 on the caller's PATH that lies, and leads, outside every
# directory the session can write; nothing when there is none.
_find_command() {
    local rest="$USER_PATH:" entry real dirs
    dirs="$(_session_dirs)"
    while [[ -n $rest ]]; do
        entry=${rest%%:*}
        rest=${rest#*:}
        [[ $entry == /* ]] || continue
        entry=${entry%/}
        [[ -f $entry/$1 && -x $entry/$1 ]] || continue
        real="$(readlink -f "$entry/$1" 2>/dev/null)"
        [[ -n $real ]] || continue
        _under_any "$(_real_dir "$entry/")" "$dirs" && continue
        _under_any "$real" "$dirs" && continue
        printf '%s\n' "$entry/$1"
        return 0
    done
    return 1
}

# Logging is switched on by MAGPIE_GPG_TOUCH_DEBUG and nothing else. A
# hook runs with the harness's environment, so for the watcher a hook
# spawns the variable goes where that environment is configured (the
# `env` block of the harness's settings), not into a terminal.
_debugging() { [[ -n ${MAGPIE_GPG_TOUCH_DEBUG:-} ]]; }

# A signature is in flight: gpg itself, or the `ssh-keygen -Y sign` git
# runs under `gpg.format=ssh`. That one signs through gpg-agent's ssh
# socket without ever starting gpg, so watching for gpg alone is blind to
# an ssh-signed commit — the same key, the same touch, no window.
# Exact-name match only — see the header.
signing_in_flight() {
    # Under `wrap` around a signing program the watcher lives exactly as
    # long as that program does, so its being alive *is* the signature
    # in flight -- no process-name probe needed (and none possible from
    # a sandbox that denies pgrep).
    [[ -n ${MAGPIE_GPG_TOUCH_WRAPPED_SIGNER:-} ]] && return 0
    [[ -n "$(signing_pids)" ]]
}

# The names a signing program runs under, as a pgrep pattern. The variable
# is a test seam: the suite starts look-alike signers, and under the real
# names a watcher armed anywhere else on the machine raised its window for
# them -- a window asking for a touch nothing was waiting for.
readonly SIGNER_NAMES=${MAGPIE_GPG_TOUCH_SIGNER_NAMES:-gpg|gpg2|ssh-keygen}

# Whether the command line in "$@" (the program, then its arguments) makes
# a signature. A process name is not enough: gpg is also what checks a
# signature (`git log --show-signature`, `git verify-commit`), reads the
# card (`--card-status`, which this script runs itself) and lists keys, and
# ssh-keygen is what verifies an ssh signature and prints fingerprints.
# None of those reaches the key, and each one that ran past SHOW_DELAY put
# a window up while a watcher was armed.
#
# gpg signs with `--sign`, `--detach-sign`, `--clearsign` and the key-
# certifying commands, or a short-option cluster holding `s` or `b`, as in
# git's own `-bsau <key>`. A cluster ends at an option that takes a value,
# whose value is the rest of the word, so `-uSB` names a key and signs
# nothing. ssh-keygen signs with `-Y sign`.
_signing_args() {
    local program=${1##*/} word prev="" cluster ch i
    shift
    if [[ $program == *ssh-keygen ]]; then
        for word in "$@"; do
            [[ $prev == -Y && $word == sign ]] && return 0
            prev=$word
        done
        return 1
    fi
    for word in "$@"; do
        case $word in
            --) return 1 ;;
            --sign|--detach-sign|--clearsign|--clear-sign) return 0 ;;
            --sign-key|--lsign-key|--quick-sign-key|--quick-lsign-key) return 0 ;;
            --*) ;;
            -?*)
                cluster=${word#-}
                for (( i = 0; i < ${#cluster}; i++ )); do
                    ch=${cluster:i:1}
                    case $ch in
                        s|b) return 0 ;;
                        u|o|r|R|z|N|f) break ;;
                    esac
                done
                ;;
        esac
    done
    return 1
}

# This user's signing processes, one pid per line: named a signer, with a
# command line that signs. Another user's gpg asks another key. A process
# whose command line cannot be read while it is still alive counts: a
# missed window is a silent block, a false one costs a click.
signing_pids() {
    local pid args
    local -a words
    while read -r pid; do
        [[ $pid =~ ^[0-9]+$ ]] || continue
        args="$(_ps -o args= -p "$pid" 2>/dev/null)"
        if [[ -z $args ]]; then
            kill -0 "$pid" 2>/dev/null && printf '%s\n' "$pid"
            continue
        fi
        set -f
        # shellcheck disable=SC2206 # split into words, with no globbing
        words=($args)
        set +f
        _signing_args "${words[@]}" && printf '%s\n' "$pid"
    done < <(pgrep -u "$(id -u)" -x "$SIGNER_NAMES" 2>/dev/null)
    return 0
}

# pinentry is asking for the PIN and owns the screen.
pinentry_up() { pgrep -u "$(id -u)" -x 'pinentry.*' >/dev/null 2>&1; }

# Whether a touch can be asked for, for the slots an operation uses.
#
# An OpenPGP card has one touch policy per slot, and git reaches two of
# them for different things. `sig` makes an OpenPGP signature (gpg, under
# `gpg.format=openpgp`, git's default). `aut` answers every ssh request:
# the transport of a fetch, pull or push over an ssh remote, and the
# signature git makes under `gpg.format=ssh`, since `ssh-keygen -Y sign`
# signs with the key `ssh-add -L` lists. So which slot matters depends on
# the operation *and* on how signing is configured: a card whose `sig` is
# `off` and `aut` is `cached` must stay quiet for an OpenPGP commit while
# still covering the push that follows it. Asking about the card as a
# whole, as this used to, put a window up for that commit.
#
# $@ names the slots to ask about: `sign`, `auth`, or both (also the
# default). `fido` stands for a FIDO2 (`sk-`) ssh key, which asks for a
# touch on every use whatever any OpenPGP policy says, so it is always a
# yes.
#
# The policy is read from gpg's own card listing, the `uif:` record of
# `gpg --card-status --with-colons` (sign:decrypt:auth, 0 for off), and
# not from `ykman openpgp info`: ykman needs PC/SC, which the sandbox
# denies, and contends with scdaemon for the card it already holds open.
# It is asked here, before anything signs, because once a signature is
# waiting for the touch scdaemon has the card and the question would wait
# behind it.
#
# Fails only on a definite "every slot asked about is off". No card, no
# gpg, a listing without a `uif:` record -- a token that is not an
# OpenPGP card with touch support -- all mean unknown, and unknown keeps
# the window: a false alarm costs a click, a missing window a silent
# block. Unknown is not cached.
#
# Leaves the process in the state folder.
touch_may_be_needed() {
    local -a slots=("$@")
    (( ${#slots[@]} )) || slots=(sign auth)
    local slot
    for slot in "${slots[@]}"; do
        [[ $slot == fido ]] && return 0
    done
    local csign="" cauth="" uif sign auth
    # The cache holds the card's last answer, `<sign> <auth>`, each `on`
    # or `off`. An `on` for a slot asked about is believed for
    # TOUCH_POLICY_TTL_MIN; an all-`off` answer is never believed, and the
    # card is asked again.
    if _enter_state && _plain_file ./touch-policy &&
       [[ -n "$(find ./touch-policy -prune -mmin -"$TOUCH_POLICY_TTL_MIN" 2>/dev/null)" ]]; then
        read -r csign cauth < <(_file_text touch-policy) || { csign=""; cauth=""; }
        if [[ $csign =~ ^(on|off)$ && $cauth =~ ^(on|off)$ ]]; then
            _slots_answer "$csign" "$cauth" "${slots[@]}" && return 0
        fi
    fi
    # Test seam: the gpg to ask, so the tests never reach a real card.
    uif="$("${MAGPIE_GPG_TOUCH_GPG:-gpg}" --card-status --with-colons 2>/dev/null |
        sed -n 's/^uif:\([^:]*\):[^:]*:\([^:]*\):.*/\1 \2/p' | head -n 1)"
    sign=${uif%% *}
    auth=${uif#* }
    [[ $sign =~ ^[0-9]+$ && $auth =~ ^[0-9]+$ ]] || return 0
    [[ $sign == 0 ]] && sign=off || sign=on
    [[ $auth == 0 ]] && auth=off || auth=on
    _enter_state create && _put touch-policy "$sign $auth"
    _slots_answer "$sign" "$auth" "${slots[@]}"
}

# Whether any of the slots in $3... is `on`, given the sign policy $1 and
# the auth policy $2.
_slots_answer() {
    local sign=$1 auth=$2 slot
    shift 2
    for slot in "$@"; do
        case $slot in
            sign) [[ $sign == on ]] && return 0 ;;
            auth) [[ $auth == on ]] && return 0 ;;
        esac
    done
    return 1
}

# --------------------------------------------- signing configuration ---

# Which slot a signature made in directory $1 uses, as git is configured
# there: `sign` for OpenPGP, `auth` for an ssh signature made by a key the
# agent serves, `fido` for an ssh signature by a FIDO2 (`sk-`) key, and
# nothing for x509, which no OpenPGP card makes. $2 is the command, which
# can override the format with `-c gpg.format=...`. Without a directory
# to ask in, the answer is unknown, and unknown is both slots.
_signing_slot() {
    local dir=$1 command=$2 format key
    if [[ $command =~ gpg\.format=([a-z0-9]+) ]]; then
        format=${BASH_REMATCH[1]}
    elif [[ -n $dir && -d $dir ]]; then
        format="$(git -C "$dir" config --get gpg.format 2>/dev/null)"
    else
        printf 'sign auth\n'
        return 0
    fi
    case ${format:-openpgp} in
        x509) return 0 ;;
        ssh)
            key=""
            [[ -n $dir && -d $dir ]] && key="$(git -C "$dir" config --get user.signingkey 2>/dev/null)"
            key=${key/#\~/$HOME}
            if [[ $key == key::* ]]; then
                key=${key#key::}
            elif [[ -n $key && -r $key ]]; then
                key="$(head -c 64 "$key" 2>/dev/null)"
            fi
            if [[ $key == sk-* ]]; then printf 'fido\n'; else printf 'auth\n'; fi
            ;;
        *) printf 'sign\n' ;;
    esac
}

# Whether git subcommand $3, run in directory $1 as command $2, makes a
# signature at all. An explicit `-S` / `--gpg-sign` (or `tag -s` / `-u`)
# signs and `--no-gpg-sign` does not, whatever the configuration says;
# otherwise `commit.gpgsign` decides for everything that writes commits
# and `tag.gpgsign` for tags. Without a directory to ask in, it might.
_signing_enabled() {
    local dir=$1 command=$2 sub=$3 key=commit.gpgsign value
    [[ $command =~ (^|[[:space:]])--no-gpg-sign([[:space:]]|$) ]] && return 1
    [[ $command =~ (^|[[:space:]])(-S[^[:space:]]*|--gpg-sign(=[^[:space:]]*)?)([[:space:]]|$) ]] && return 0
    [[ $command =~ gpgsign=(true|yes|on|1)([[:space:]]|$) ]] && return 0
    if [[ $sub == tag ]]; then
        [[ $command =~ (^|[[:space:]])(-s|-u|--sign|--local-user(=[^[:space:]]*)?)([[:space:]]|$) ]] && return 0
        key=tag.gpgsign
    fi
    [[ -n $dir && -d $dir ]] || return 0
    value="$(git -C "$dir" config --type=bool --get "$key" 2>/dev/null)"
    [[ $value == true ]]
}

# The directory git will run in for the command in $2, started in $1: a
# leading `cd <dir>` or a `git -C <dir>` moves it, and an agent's command
# routinely starts with one. Quotes around the path are dropped; anything
# fancier than a plain path leaves the starting directory.
_command_dir() {
    local dir=$1 command=$2 target=""
    if [[ $command =~ git[[:space:]]+-C[[:space:]]+([\"\']?)([^[:space:]\"\';&|]+) ]]; then
        target=${BASH_REMATCH[2]}
    elif [[ $command =~ (^|[;&|(][[:space:]]*)cd[[:space:]]+([\"\']?)([^[:space:]\"\';&|)]+) ]]; then
        target=${BASH_REMATCH[3]}
    fi
    if [[ -n $target ]]; then
        target=${target/#\~/$HOME}
        [[ $target == /* ]] || target="${dir:-.}/$target"
        dir=$target
    fi
    printf '%s\n' "$dir"
}

# The card slots the command in $2, run in directory $1, can make wait for
# a touch, as words for touch_may_be_needed, or nothing when it reaches
# the key not at all: a commit in a repository that does not sign, say.
# Every match of the arm pattern is classified, so a chain like
# `git commit && git push` asks about both.
_slots_for() {
    local dir=$1 command=$2 match word slots=" "
    while IFS= read -r match; do
        # The pattern takes the characters around the word with it; what
        # is left is `git ... <subcommand>`, `gh ...` or a program.
        match=$(printf '%s' "$match" | sed -E 's/^[[:space:];&|(`"'"'"'/]+//; s/[[:space:];&|)`"'"'"']+$//')
        case $match in
            git*)
                word=${match##*[[:space:]]}
                case $word in
                    commit|tag|merge|rebase|revert|cherry-pick|am)
                        _signing_enabled "$dir" "$command" "$word" &&
                            slots+="$(_signing_slot "$dir" "$command") "
                        ;;
                    pull)
                        slots+="auth "
                        _signing_enabled "$dir" "$command" "$word" &&
                            slots+="$(_signing_slot "$dir" "$command") "
                        ;;
                    *) slots+="auth " ;;
                esac
                ;;
            gh*) slots+="auth " ;;
            *)
                case ${match##*/} in
                    gpg|gpg2) slots+="sign " ;;
                    vetted-op-git)
                        slots+="auth "
                        _signing_enabled "$dir" "$command" commit &&
                            slots+="$(_signing_slot "$dir" "$command") "
                        ;;
                    *) slots+="auth " ;;
                esac
                ;;
        esac
    done < <(printf '%s' "$command" | grep -oE "$KEY_PATTERN" 2>/dev/null)
    # Deduplicated, on one line.
    printf '%s\n' $slots | sort -u | tr '\n' ' ' | sed 's/ $//'
}

# The ssh agent sockets a request to the key can arrive through: gpg-agent's
# (ssh transport and `ssh-keygen -Y sign` under `enable-ssh-support`) and
# whatever SSH_AUTH_SOCK names, which is usually the same file and
# otherwise the system ssh-agent. One path per line, deduplicated.
agent_sockets() {
    {
        gpgconf --list-dirs agent-ssh-socket 2>/dev/null
        [[ -n ${SSH_AUTH_SOCK:-} ]] && printf '%s\n' "$SSH_AUTH_SOCK"
    } | sed '/^$/d' | sort -u
}

# Rows the kernel's unix-socket table holds for the sockets in $1 (one
# path per line): the listener, plus one for each connection the agent
# has accepted and not yet closed. Linux keeps the table in /proc and
# lists an accepted socket under the path it was accepted on; macOS has
# no /proc, and lsof's unix-socket listing shows the same rows there.
# The absolute number means little — what the watcher reads is the
# change against its baseline.
agent_socket_rows() {
    local sockets=$1 rows
    [[ -n $sockets ]] || { printf '0\n'; return 0; }
    if [[ -r /proc/net/unix ]]; then
        rows="$(grep -cF -f <(printf '%s\n' "$sockets") /proc/net/unix 2>/dev/null)"
    else
        rows="$(lsof -U -n 2>/dev/null | grep -cF -f <(printf '%s\n' "$sockets"))"
    fi
    printf '%s\n' "${rows:-0}"
}

# --------------------------------------------------- scdaemon's log ---

# What the card is doing, read from scdaemon's own record of its requests
# rather than guessed from process names and socket counts.
#
# Every operation that can wait for a touch reaches the card through
# scdaemon: `PKSIGN` for a signature (gpg, and ssh-keygen -Y sign through
# the agent), `PKAUTH` for an ssh authentication, `PKDECRYPT` for a
# decryption. With `debug ipc` in scdaemon.conf, scdaemon logs each request
# line it receives and each reply it sends:
#
#   ... scdaemon[812] DBG: chan_7 <- PKSIGN --hash=sha256 OPENPGP.1
#   ... scdaemon[812] DBG: chan_7 -> INQUIRE NEEDPIN ||Please unlock ...
#   ... scdaemon[812] DBG: chan_7 <- [Confidential data not shown]
#   ... scdaemon[812] DBG: chan_7 <- END
#   ... scdaemon[812] DBG: chan_7 -> OK
#
# Between the request and its OK or ERR the card holds the operation. While
# a NEEDPIN inquiry is open the PIN is being asked for; once it is answered,
# or when none is asked, the card has the request, and a card that has not
# answered past SHOW_DELAY is waiting for its touch: a signature without
# one is back in well under a second. Nothing else -- a gpg that verifies,
# a look-alike process, a connection to the agent for a key that is not on
# the card -- writes such a request, so nothing else raises the window.
#
# gpg-agent sends the PIN as confidential data, which the log records as
# "[Confidential data not shown]". `debug cardio` and the `expert` and
# `guru` levels log the card's own traffic as well, and are not needed.
#
# Opt-in, since it is the operator's scdaemon.conf (see
# docs/setup/secure-agent-setup.md). Without a log that scdaemon is
# writing now, the watcher keeps the heuristics above.

# The scdaemon log to read, or nothing: the last `log-file` in
# scdaemon.conf, when `debug ipc` (or the `basic` or `advanced` level,
# which include it) is set beside it, and the file is a regular file of
# this user's. The environment variable is a test seam naming the file.
scd_log() {
    local path conf home debug
    if [[ -n ${MAGPIE_GPG_TOUCH_SCD_LOG:-} ]]; then
        path=$MAGPIE_GPG_TOUCH_SCD_LOG
    else
        home="$(gpgconf --list-dirs homedir 2>/dev/null)" || return 0
        conf="$home/scdaemon.conf"
        [[ -f $conf && ! -L $conf && -r $conf ]] || return 0
        debug="$(sed -nE 's/^[[:space:]]*(debug|debug-level)[[:space:]]+//p' "$conf" 2>/dev/null)"
        printf '%s\n' "$debug" | grep -Eqw 'ipc|basic|advanced' || return 0
        path="$(sed -nE 's/^[[:space:]]*log-file[[:space:]]+//p' "$conf" 2>/dev/null | tail -n 1)"
        path=${path%"${path##*[![:space:]]}"}
        [[ $path == "~/"* ]] && path="$HOME/${path#\~/}"
    fi
    [[ $path == /* && -f $path && ! -L $path && -O $path && -r $path ]] || return 0
    printf '%s\n' "$path"
}

# The size of file $1 in bytes, 0 when it cannot be read.
_file_size() {
    local size
    size="$(wc -c <"$1" 2>/dev/null)" || size=0
    printf '%s\n' "$(( ${size//[[:space:]]/} + 0 ))"
}

# Read what scdaemon logged since `scd_offset` and bring `scd_state` up to
# date: one `<channel>:<phase>` word per open card request, the phase `p`
# while its PIN is asked for and `c` once the card has it. Sets
# `scd_probed` when the line the liveness probe asks for went by. A line
# still being written is left for the next call. The caller holds these as
# its own locals; the log's text never reaches a variable, so the trace
# a debugging watcher writes holds channel names and nothing else.
_scd_advance() {
    local log=$1 size out
    size="$(_file_size "$log")"
    if (( size < scd_offset )); then
        # Truncated or replaced: whatever was open went with it.
        scd_offset=0
        scd_state=""
    fi
    (( size > scd_offset )) || return 0
    out="$(tail -c +"$(( scd_offset + 1 ))" "$log" 2>/dev/null | head -c "$(( size - scd_offset ))" |
        LC_ALL=C awk -v state="$scd_state" -v total="$(( size - scd_offset ))" '
            function apply(line,   at, chan, dir, rest) {
                if (!match(line, /chan_[0-9A-Fa-fx]+ (<-|->) /)) return
                at = substr(line, RSTART, RLENGTH)
                rest = substr(line, RSTART + RLENGTH)
                chan = at; sub(/ .*/, "", chan)
                dir = (at ~ /<-/) ? "in" : "out"
                if (dir == "in") {
                    if (rest ~ /^(PKSIGN|PKAUTH|PKDECRYPT)([ \t]|$)/) open[chan] = "c"
                    else if ((chan in open) && open[chan] == "p" && rest ~ /^(END|CAN)([ \t]|$)/) open[chan] = "c"
                    else if (rest ~ /^GETINFO pid([ \t]|$)/) probed = 1
                } else if (chan in open) {
                    if (rest ~ /^INQUIRE NEEDPIN([ \t]|$)/) open[chan] = "p"
                    else if (rest ~ /^(OK|ERR)([ \t]|$)/) delete open[chan]
                }
            }
            BEGIN {
                n = split(state, words, " ")
                for (i = 1; i <= n; i++) {
                    split(words[i], kv, ":")
                    if (kv[1] != "") open[kv[1]] = kv[2]
                }
            }
            NR > 1 { apply(prev); used += length(prev) + 1 }
            { prev = $0 }
            END {
                if (NR && used + length(prev) + 1 <= total) { apply(prev); used += length(prev) + 1 }
                line = ""
                for (chan in open) line = line chan ":" open[chan] " "
                print used + 0
                print probed + 0
                print line
            }')" || return 0
    local used probed state
    out+=$'\n'
    used=${out%%$'\n'*}
    out=${out#*$'\n'}
    probed=${out%%$'\n'*}
    state=${out#*$'\n'}
    state=${state%$'\n'}
    state=${state% }
    [[ $used =~ ^[0-9]+$ ]] || return 0
    scd_offset=$(( scd_offset + used ))
    scd_state=$state
    [[ $probed == 1 ]] && scd_probed=1
    return 0
}

# Whether scdaemon is writing log $1 now, with its requests in it. A
# scdaemon started before `debug ipc` was configured is still running on
# its old settings, and a log it never writes would hide every touch, so
# the watcher asks it a question that changes nothing and touches no card
# -- its pid -- and looks for the request in the log. A second is long
# enough; past it, or when the agent cannot be reached, the answer is no.
scd_log_live() {
    local log=$1 asker i
    scd_offset="$(_file_size "$log")"
    scd_state=""
    scd_probed=0
    # Test seam: the gpg-connect-agent to ask.
    "${MAGPIE_GPG_TOUCH_CONNECT_AGENT:-gpg-connect-agent}" 'SCD GETINFO pid' /bye >/dev/null 2>&1 &
    asker=$!
    for (( i = 0; i < 10; i++ )); do
        _scd_advance "$log"
        (( scd_probed )) && break
        sleep 0.1
    done
    kill "$asker" 2>/dev/null
    wait "$asker" 2>/dev/null
    (( scd_probed ))
}

# ---------------------------------------------------------------- arm ---

# Subcommands that can reach the key: the ones that sign under this
# config, and the ones that talk to a remote and so authenticate over
# ssh. Broad on purpose: a false positive costs one short-lived watcher,
# a false negative costs a silent block with no window. The subcommand
# may be followed by whitespace, the end of the command, or whatever
# ends a shell word — `git commit;`, `git commit)` and `git commit | tee`
# sign just as much as `git commit -m`. The plumbing and porcelain that
# reach a remote without being `fetch` or `push` count too: `archive
# --remote`, `fetch-pack` / `send-pack`, `lfs` (git-lfs-authenticate runs
# over ssh), `subtree push`, `svn` (svn+ssh), `maintenance run` (its
# prefetch task fetches) and `request-pull` (it asks the remote for the
# commit).
readonly KEY_SUBCOMMANDS='commit|tag|merge|rebase|revert|cherry-pick|am|push|pull|fetch-pack|fetch|clone|ls-remote|remote|submodule|archive|send-pack|lfs|subtree|svn|maintenance|request-pull'

# The same reach, without git in front of it. An ssh transport asks the
# key for its authentication touch before anything moves, and gpg asks
# for the signing touch straight through the OpenPGP card, so a bare
# `scp`, `rsync -e ssh` or `gpg --detach-sign` blocks exactly as a
# `git push` does — and, until these were listed, blocked with no
# window. The word has to end where a shell word ends, which is what
# keeps `ssh-agent` (starts one, never asks the key) and `sshuttle` out
# while leaving `ssh-keygen -Y sign` and `ssh-add -l` in. Longer names
# lead the alternation so the match cannot stop short at `ssh`.
# `vetted-op-git` pushes over ssh outside the sandbox (tools/vetted-ops), and
# it is started by its launcher, so no git word precedes the push it runs.
readonly KEY_COMMANDS='vetted-op-git|ssh-keygen|ssh-add|ssh|scp|sftp|sshfs|rsync|svn|gpg2|gpg'

# gh runs git for these, over ssh when its git_protocol is ssh: `create`
# pushes a branch or repository that is not on GitHub yet. Options
# may stand before the command group or between it and the command
# (`gh -R owner/repo pr checkout 1`, `gh pr -R owner/repo checkout 1`), and
# `co` is gh's own alias for `pr checkout`, both on its own (`gh co 1`)
# and under `pr`.
readonly GH_OPTIONS='([[:space:]]+-[^[:space:];&|]*([[:space:]]+[^-[:space:];&|][^[:space:];&|]*)?)*'
readonly GH_GIT_COMMANDS="gh[\"']?${GH_OPTIONS}[[:space:]]+(repo${GH_OPTIONS}[[:space:]]+(clone|create|fork|sync)|pr${GH_OPTIONS}[[:space:]]+(checkout|co|create)|co)"

# What may stand right before a command word, and right after one. Besides
# the shell separators: a `/`, for a command named by its path
# (`/usr/bin/git push`, `/opt/homebrew/bin/ssh host`), and quotes or a
# backtick, for one handed to a shell as a string (`bash -c "git push"`,
# `sh -c 'ssh host'`). A dot is not among them, which keeps `~/.ssh`
# quiet.
readonly WORD_START="(^|[;&|(\`\"'/]|[[:space:]])"
readonly WORD_END="([[:space:];&|)\`\"']|$)"

# One shell word of a git global option or its value: unquoted characters,
# or a quoted span, which may hold spaces. Without the quoted spans
# `git -c user.name="Jane Doe" commit` and `git --git-dir=/x commit` sign
# with no window, because the option no longer looks like one word. A
# backslash takes the character after it, so `O\'Brien` opens no quote,
# and so it does inside bash's `$'...'`, where `$'O\'Brien'` is one word.
readonly GIT_OPTION_WORD="(\\\\.|\\\$'([^'\\\\]|\\\\.)*'|[^[:space:]\"'\\\\]|\"([^\"\\\\]|\\\\.)*\"|'[^']*')"

# Everything above as one pattern: a git subcommand that can reach the key,
# a gh command that runs git over ssh, or a program that reaches it on its
# own. `arm` asks whether a command has any match; `_slots_for` classifies
# each one.
readonly KEY_PATTERN="${WORD_START}(git[\"']?([[:space:]]+-${GIT_OPTION_WORD}*([[:space:]]+${GIT_OPTION_WORD}+)?)*[[:space:]]+($KEY_SUBCOMMANDS)|$GH_GIT_COMMANDS|($KEY_COMMANDS))${WORD_END}"

# A screen to draw on, and something to draw the window with.
#
# On macOS both questions collapse into one: a logged-in user always has
# the window server — there is no DISPLAY to test — and the fallbacks the
# Linux side leans on do not exist there, so the only thing left to ask is
# whether a python that can import tkinter is around.
_gui_available() {
    # Test seam: the ownership tests need arm to really spawn a watcher,
    # which the dry-run seam cannot do -- it reports and returns.
    [[ -n ${MAGPIE_GPG_TOUCH_ASSUME_GUI:-} ]] && return 0
    if [[ $PLATFORM == Darwin ]]; then
        _tk_python >/dev/null
    else
        [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]] || return 1
        command -v zenity >/dev/null 2>&1 || _gi_python >/dev/null
    fi
}

# The prefix that makes a command the leader of its own session, so the
# single group kill in disarm takes down the watcher and any window it
# spawned. macOS ships no setsid(1); perl's POSIX::setsid does the same
# job.
#
# A prefix rather than a wrapper function on purpose: the caller records
# `$!` as the group to kill, so whatever it backgrounds has to *become*
# the watcher. A function would put a subshell in between, and the pid
# written to the file would lead no group at all — disarm would then kill
# nothing and leave the window up.
SESSION_LAUNCHER=()
_set_session_launcher() {
    # By their full paths: the watcher is started with the caller's PATH.
    local launcher
    if launcher="$(command -v setsid)"; then
        SESSION_LAUNCHER=("$launcher")
    else
        launcher="$(command -v perl)"
        SESSION_LAUNCHER=("${launcher:-perl}" -e 'use POSIX qw(setsid); setsid() or die "setsid: $!"; exec @ARGV or die "exec: $!"' --)
    fi
}

# ---------------------------------------------------------- ownership ---

# The harness process that ran this hook. Claude Code on Linux runs a
# hook command through `sh -c`, so the hook's own parent is that shell,
# which exits the moment the hook returns: a watcher told to outlive it
# ends on its first poll, before the key has blocked. Shells between
# the hook and the harness are skipped; where the harness starts the
# hook directly, this is just $PPID.
_find_harness_pid() {
    local pid=$PPID ppid comm
    while read -r ppid comm < <(ps -o ppid= -o comm= -p "$pid" 2>/dev/null); do
        case ${comm##*/} in
            sh|bash|dash|zsh|-sh|-bash|-zsh) ;;
            *) break ;;
        esac
        [[ $ppid -gt 1 ]] || break
        pid=$ppid
    done
    printf '%s\n' "$pid"
}

# The key a signing context is known by, stable from its arm to its
# disarm and distinct from every other context's. An agent session is
# identified by the session id the harness puts in both hook payloads;
# a wrapped git by the wrapper's own pid. The fallback covers a harness
# that sends no session id: the harness process is the same for that
# session's arm and its disarm.
#
# $2 is the tool-call id, also in both payloads, and names one command of
# the session: `s-<session>.<tool call>`. Neither part can hold a dot, so
# the session's own id is always what precedes it. A harness that sends no
# tool-call id gets one context for the whole session.
_owner_id() {
    local session=${1:-} tool=${2:-} id
    [[ -z $session ]] && session=${CLAUDE_SESSION_ID:-}
    if [[ -n $session ]]; then
        id="s-${session//[^A-Za-z0-9_-]/_}"
    else
        id="h-$(_find_harness_pid)"
    fi
    printf '%s\n' "$id${tool:+.${tool//[^A-Za-z0-9_-]/_}}"
}

# Read all registrations, in one process, into _owners: a line for each,
#
#   <id> <owner> <watcher> <baseline or -> <owner state> <watcher state>
#
# where a state is `live`, `gone`, or `denied` for a process that may not be
# signalled. A file that is no registration has gone pids 0. When not all names
# were looked at, the last line is for `+`, which is no id.
#
# Of more than OWNERS_MAX, the ones past that number are removed, but never $1.
# Any of them may be a session's own. Its command then goes on without a window
# at worst, and its next one registers anew. Also removed: names that are no
# ids, and what a writer that died left half-written.
_owners=""
_scan_owners() {
    _owners=""
    [[ -d ./owners ]] || return 0
    _owners="$(_in_folder owners _list_owners "${1:-}")"
}
_list_owners() {
    _perl 'use Fcntl;
        my ($keep, $names_max, $max, $remove) = @ARGV;
        sub state_of { $_[0] < 2 ? "gone" : kill(0, $_[0]) ? "live" : $! == 1 ? "denied" : "gone" }
        opendir my $d, "." or exit 3;
        my ($looked, $kept, @names) = (0, 0);
        push @names, $keep if length $keep && lstat "./$keep";
        while ($looked < $names_max && defined(my $name = readdir $d)) {
            $looked++;
            push @names, $name unless $name =~ /^\.\.?\z/ || $name eq $keep;
        }
        for my $name (@names) {
            if ($name =~ /^\./) {
                my @at = lstat "./$name";
                unlink "./$name" if @at && $at[9] < time - 60 && $remove-- > 0;
                next;
            }
            if ($name !~ /^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)?\z/ || ++$kept > $max) {
                last if $remove-- <= 0;
                unlink "./$name" or rmdir "./$name";
                next;
            }
            my ($text, $f) = "";
            sysopen($f, "./$name", O_RDONLY | O_NOFOLLOW | O_NONBLOCK) &&
                -f $f && (stat _)[3] == 1 && sysread $f, $text, 200;
            my ($owner, $watcher, $baseline) =
                $text =~ /^([1-9][0-9]{0,8}) ([1-9][0-9]{0,8})(?: (0|[1-9][0-9]{0,8}))?$/m;
            ($owner, $watcher) = (0, 0) unless $owner && $owner > 1 && $watcher > 1;
            rmdir "./$name" unless $owner;
            print join(" ", $name, $owner, $watcher, $baseline // "-", state_of($owner), state_of($watcher)), "\n";
        }
        print "+ 0 0 - live live\n" if $looked >= $names_max || $remove < 0;
    ' "$1" "$FOLDER_NAMES_MAX" "$OWNERS_MAX" "$FOLDER_REMOVE_MAX"
    case $? in 0|3) return 0 ;; esac
    _list_owners_slow "$1"
}
_list_owners_slow() {
    local name owner watcher baseline n=0
    local -a over=()
    for name in ${1:+"$1"} *; do
        [[ -e ./$name || -L ./$name ]] || continue
        (( n > 0 )) && [[ $name == "$1" ]] && continue
        n=$(( n + 1 ))
        (( n <= FOLDER_REMOVE_MAX )) || break
        if (( n > OWNERS_MAX_SLOW )) || ! _valid_id "$name"; then
            over+=("./$name")
            continue
        fi
        read -r owner watcher baseline < <(_file_text "$name")
        [[ $owner =~ ^[1-9][0-9]{0,8}$ && $watcher =~ ^[1-9][0-9]{0,8}$ ]] || { owner=0; watcher=0; }
        [[ $baseline =~ ^(0|[1-9][0-9]{0,8})$ ]] || baseline=-
        printf '%s %s %s %s %s %s\n' "$name" "$owner" "$watcher" "$baseline" \
            "$(_state_of "$owner")" "$(_state_of "$watcher")"
    done
    (( ${#over[@]} )) && rm -f "${over[@]}" 2>/dev/null
    (( n <= FOLDER_REMOVE_MAX )) || printf '+ 0 0 - live live\n'
}
_state_of() {
    if (( $1 < 2 )); then printf 'gone'
    elif kill -0 "$1" 2>/dev/null; then printf 'live'
    elif _gone "$1"; then printf 'gone'
    else printf 'denied'
    fi
}

# The registered contexts of the session whose own id is $1, one line each as
# above: the session-wide one, and one per command.
_session_contexts() {
    local id rest
    _scan_owners "$1"
    while read -r id rest; do
        [[ $id == "$1" || $id == "$1".* ]] && printf '%s %s\n' "$id" "$rest"
    done < <(printf '%s\n' "$_owners")
    return 0
}

# Those of them that are watching right now, owner and watcher both alive, as
# `<id> <baseline or ->`.
_live_session_contexts() {
    local id baseline owner_state watcher_state
    while read -r id _ _ baseline owner_state watcher_state; do
        [[ $owner_state == live && $watcher_state == live ]] && printf '%s %s\n' "$id" "$baseline"
    done < <(_session_contexts "$1")
    return 0
}

# A registration records two pids: the owner, whose death means the
# context is gone however it went, and the watcher, which is the only
# process this owner may kill. A third field, when there is one, is the
# connection count the watcher started from, for a sibling to share.
_register() {
    local id=$1 owner=$2 watcher=$3 baseline=${4:-}
    _in_folder owners _put "$id" "$owner $watcher${baseline:+ $baseline}"
}

# Sets _owner_pid / _watcher_pid from the registration of context $1, or fails.
# Both pids are plain decimal numbers above 1, short enough for any pid; a file
# with anything else is no registration.
_owner_pid=""
_watcher_pid=""
_read_registration() {
    local reg="./owners/$1"
    _owner_pid=""
    _watcher_pid=""
    _valid_id "$1" || return 1
    _plain_file "$reg" || return 1
    read -r _owner_pid _watcher_pid _ < <(_in_folder owners _file_text "$1") || return 1
    [[ $_owner_pid =~ ^[1-9][0-9]{0,8}$ && $_watcher_pid =~ ^[1-9][0-9]{0,8}$ ]] &&
        (( _owner_pid > 1 && _watcher_pid > 1 ))
}

# The system's own ps, whatever PATH holds.
_ps() { command -p ps "$@"; }

# Whether pid $1 is a watcher this script started for this user: 0 when it
# is, 1 when it is another process, 2 when there is no telling, because it is
# gone or `ps` may not run (a macOS sandbox denies it). The command line ends
# the same whatever still stands before it: setsid, perl, env or bash.
_is_watcher() {
    local shown uid
    shown="$(_ps -ww -o uid= -o command= -p "$1" 2>/dev/null)"
    shown=${shown#"${shown%%[![:space:]]*}"}
    uid=${shown%%[[:space:]]*}
    [[ -n $uid ]] || return 2
    [[ $uid == "$EUID" && $shown == *" $SELF _watch" ]]
}

# Whether pid $1 is gone. One this process may not signal, as in a sandbox, is
# not gone.
_gone() {
    local err
    err="$(LC_ALL=C; kill -0 "$1" 2>&1)" && return 1
    [[ $err != *"not permitted"* ]]
}

# Take down one owner's watcher: the group, for the window it may have
# spawned, and the pid itself for a watcher too young to have called
# setsid and leading no group of its own. Only a process that is that watcher
# is signalled. The caller removes the registration either way, and a watcher
# whose registration is gone leaves by itself (see _still_registered), so one
# that `ps` cannot confirm ends a poll later.
_kill_watcher() {
    _is_watcher "$1" || return 0
    kill -- -"$1" "$1" 2>/dev/null || true
}

# ----------------------------------------------------------- context ---

#: Longest command kept on disk. The window truncates again for its own
#: width; this only stops a multi-kilobyte heredoc — the shape of an
#: agent's `git commit -F -` — from being written out on every arm.
readonly CONTEXT_COMMAND_MAX=400

# One line, no control characters. A command reaches here straight from
# a hook payload or a terminal argv, and both routinely carry newlines
# (a heredoc, a quoted commit message); a second line in a two-line file
# would be read back as neither the directory nor the command.
_flatten() {
    printf '%s' "$1" |
        tr '\n\r\t\v\f\0' '      ' |
        sed -e 's/  */ /g' -e 's/^ //' -e 's/ $//' |
        cut -c "1-$CONTEXT_COMMAND_MAX"
}

# Passwords in a URL are the one secret that routinely rides in an argv
# this script matches: `git push https://user:token@host/repo` is a
# documented git spelling, and the overlay puts what it is given across
# the whole screen — the moment somebody is most likely to be sharing it.
# Nothing else is scrubbed; this is not a general redactor, and a command
# that carries a secret anywhere else still shows it.
_scrub() {
    printf '%s' "$1" | sed -E 's#(://[^/@:[:space:]]+):[^/@[:space:]]+@#\1:***@#g'
}

# Record what this owner's touch is for. Best-effort throughout: a
# window with no context is the old behaviour, and never a reason to
# fail the commit the hook is standing in front of.
_write_context() {
    local id=$1 cwd=$2 command=$3
    _make_folder context || return 0
    _in_folder context _put "$id" \
        "$(_flatten "$cwd")"$'\n'"$(_scrub "$(_flatten "$command")")"
    # What the previous command signed is not what this one will: the
    # signing wrapper records the new object once git hands it over.
    _remove_from context "$id.object"
    return 0
}

# Remove everything the contexts in $@ left.
_forget() {
    local id
    local -a files=()
    _remove_from owners "$@"
    for id in "$@"; do
        files+=("$id" "$id.signer" "$id.object" "$id.background")
    done
    _remove_from context "${files[@]}"
    return 0
}

# Tell the live watcher of context $1 that its command went to the
# background. Fails when there is no such watcher, or no way to tell it.
_mark_background() {
    _read_registration "$1" && kill -0 "$_watcher_pid" 2>/dev/null || return 1
    [[ -e ./context/$1.background ]] && return 0
    _in_folder context _new_file "$1.background" ""
}

# A context whose owner is gone left its watcher behind, and a watcher
# nobody will disarm holds its window until MAX_WAIT. This is what turns
# a crashed session from a ten-minute stuck overlay into nothing at all.
#
# The registration of $1, the caller's own, is the last to go when there are too
# many. Sets _owners_left to how many are left. Only a few watchers are killed,
# since each takes a `ps`; the others see that their owner is gone by themselves.
_owners_left=0
_sweep_owners() {
    local id watcher owner_state watcher_state kills=0
    local -a over=()
    _owners_left=0
    _enter_state || return 0
    _scan_owners "${1:-}"
    while read -r id _ watcher _ owner_state watcher_state; do
        [[ -n $id ]] || continue
        if [[ $owner_state != gone ]]; then
            _owners_left=$(( _owners_left + 1 ))
            continue
        fi
        if [[ $watcher_state != gone ]] && (( kills < 5 )); then
            kills=$(( kills + 1 ))
            _kill_watcher "$watcher"
        fi
        over+=("$id")
    done < <(printf '%s\n' "$_owners")
    (( ${#over[@]} )) && _forget "${over[@]}"
    return 0
}

# The transcript that will hold the result of the tool call in payload $1:
# the session's, or the subagent's own beside it. Nothing for a payload
# that names none, or no tool call to look for.
_transcript_for() {
    local path agent
    path="$(printf '%s' "$1" | jq -r 'select(.tool_use_id) | .transcript_path // empty' 2>/dev/null)"
    [[ -n $path ]] || return 0
    agent="$(printf '%s' "$1" | jq -r '.agent_id // empty' 2>/dev/null)"
    if [[ $agent =~ ^[A-Za-z0-9_-]+$ && $path != */subagents/* ]]; then
        path="${path%.jsonl}/subagents/agent-$agent.jsonl"
    fi
    printf '%s\n' "$path"
}

# Whether tool call $3 was refused, by its result in transcript $1 after
# byte $2. A call another PreToolUse hook blocks, or the user rejects at the
# prompt, gets an error result and no hook at all, so nothing disarms it. A
# launch in the background gets a result too, but not an error; a command
# that ran and failed gets one, and is over just the same.
#
# The transcript's format is not documented. If it changes, this finds
# nothing and the watch lasts until MAX_WAIT.
_refused() {
    [[ -n $1 && -n $3 && -r $1 ]] || return 1
    tail -c "+$(( $2 + 1 ))" "$1" 2>/dev/null |
        grep -aF "\"tool_use_id\":\"$3\"" |
        jq -Rn --arg id "$3" '
            any(inputs | fromjson? | .message.content? | arrays | .[] | objects;
                .tool_use_id == $id and .is_error == true)' 2>/dev/null |
        grep -qx true
}

# The context this watcher belongs to, as whoever started it says.
WATCH_ID=${MAGPIE_GPG_TOUCH_CONTEXT:-}
WATCH_ID=${WATCH_ID##*/}
_valid_id "$WATCH_ID" || WATCH_ID=""
readonly WATCH_ID

# Whether this watcher's context still names it. Removing the registration is
# how a disarm ends a watch it cannot signal, and a later arm of the same
# context replaces it. The hook registers just after it starts the watcher, so
# one not named yet waits REGISTER_WAIT for it. Always so for a wrapper's
# watcher (`p-`), which ends with the wrapper.
_registered=0
_still_registered() {
    case $WATCH_ID in s-*|h-*) ;; *) return 0 ;; esac
    if _read_registration "$WATCH_ID" && [[ $_watcher_pid == "$$" ]]; then
        _registered=1
        return 0
    fi
    (( ! _registered && SECONDS < REGISTER_WAIT ))
}

# The watch ended with no disarm to clean up after it: take its own
# registration along. A wrapper's (`p-`) is the wrapper's to remove.
_end_own_watch() {
    case $WATCH_ID in s-*|h-*) ;; *) return 0 ;; esac
    _read_registration "$WATCH_ID" && [[ $_watcher_pid == "$$" ]] || return 0
    _forget "$WATCH_ID"
    _cleanup_if_idle
}

# Nothing is signing anywhere: drop the shared state, so the next touch
# starts from a clean slate rather than inheriting a dismissal or a lock
# left by a holder that is no longer around.
_cleanup_if_idle() {
    local entry n=0
    _sweep_owners
    [[ -n $STATE_AT ]] && (( _owners_left == 0 )) || return 0
    # No owner left means no context belongs to anybody, including the
    # temporary files of a writer that died mid-write.
    for entry in dismissed window.lock context; do
        [[ -e ./$entry || -L ./$entry ]] || continue
        _discard "$entry"
        [[ -e ./$entry || -L ./$entry ]] && _rename "$entry" "$entry.released.$$.$RANDOM"
    done
    # An older version left the claims.
    for entry in ./*.released.* ./window.lock.claim.*; do
        [[ -e $entry || -L $entry ]] || continue
        _discard "${entry#./}"
        n=$(( n + 1 ))
        (( n < 2 )) || break
    done
    return 0
}

# ------------------------------------------------------- window lease ---

# A lease is a symbolic link whose text is its holder's pid; it leads nowhere
# and nothing follows it. Creating one either gets the name or does not, only one
# caller can be the one that did, and the text is there as soon as the name is:
# no flock(1), no moment at which a lease shows without its holder's pid, and no
# file on the way that could be another by the time it is used.
#
# `holder` names the first holder. A lease whose holder died is taken over by
# creating `after.<n>.<pid>`, the n-th takeover, from the dead holder <pid>;
# the last link of that chain names the holder of now. Nothing is removed on
# the way, so a caller that comes late to a takeover loses the name to the
# one before it, or, when the lease has changed hands since, leaves a link
# that no chain leads to. Anything else under one of those names, such as the
# file of an older version, is nobody's lease and is taken over like a dead
# holder's, as pid 0.
#
# After LEASE_CHAIN_MAX links the chain is used up. The one caller that creates
# `cleared` then takes the whole folder out of the way and starts a new one.

# Print the pid in the last link of the chain, empty for none, and the name that
# would take over from it.
_lease_chain() {
    local pid holder="" next=holder n=0
    while [[ -e ./$next || -L ./$next ]]; do
        if (( n == LEASE_CHAIN_MAX )); then
            holder=""
            break
        fi
        pid="$(readlink "./$next" 2>/dev/null)"
        [[ $pid =~ ^[1-9][0-9]{0,8}$ ]] || pid=0
        holder=${pid#0}
        next="after.$n.$pid"
        n=$(( n + 1 ))
    done
    (( n == LEASE_CHAIN_MAX )) && next=cleared
    printf '%s %s\n' "$holder" "$next"
}

# Set _lease_holder and _lease_next to those two.
_read_lease() {
    local chain
    _lease_holder=""
    _lease_next=holder
    [[ -d ./window.lock ]] && chain="$(_in_folder window.lock _lease_chain)" || return 0
    _lease_holder=${chain% *}
    _lease_next=${chain#* }
}

_lease_acquire() {
    mkdir ./window.lock 2>/dev/null
    _read_lease
    [[ -z $_lease_holder ]] || _gone "$_lease_holder" || return 1
    _in_folder window.lock _new_link "$$" "$_lease_next" || return 1
    if [[ $_lease_next == cleared ]]; then
        _put_away window.lock
        mkdir ./window.lock 2>/dev/null
        _in_folder window.lock _new_link "$$" holder || return 1
    fi
    _lease_held
}

_lease_held() {
    _read_lease
    [[ $_lease_holder == "$$" ]]
}

# The rename ends the lease in one step. Removed in place, the directory could
# take along the lease of whoever comes next.
_lease_release() {
    _lease_held && _put_away window.lock
    return 0
}

arm() {
    if [[ -z ${MAGPIE_GPG_TOUCH_DRY_RUN:-} ]]; then
        _gui_available || return 0
    fi

    local payload command_text session tool cwd
    payload="$(cat)"
    command_text="$(printf '%s' "$payload" | jq -r '.tool_input.command // empty' 2>/dev/null)"
    [[ -n $command_text ]] || return 0
    session="$(printf '%s' "$payload" | jq -r '.session_id // empty' 2>/dev/null)"
    tool="$(printf '%s' "$payload" | jq -r '.tool_use_id // empty' 2>/dev/null)"
    # Where the blocked command runs, for the window to name. The
    # harness sends it; a payload without one leaves the line off rather
    # than substituting this hook's own directory, which is the
    # harness's and not the command's.
    cwd="$(printf '%s' "$payload" | jq -r '.cwd // empty' 2>/dev/null)"

    printf '%s' "$command_text" | grep -Eq "$KEY_PATTERN" || return 0

    # Which slots of the card this command can wait on, as signing is
    # configured where it runs: none for a commit in a repository that does
    # not sign, the signature slot for an OpenPGP one, the authentication
    # slot for a push. A card whose slots in that list are all `off` never
    # asks, and needs no watcher.
    local -a slots
    # shellcheck disable=SC2207 # a list of plain words
    slots=($(_slots_for "$([[ -n $cwd ]] && _command_dir "$cwd" "$command_text")" "$command_text"))
    (( ${#slots[@]} )) || return 0
    touch_may_be_needed "${slots[@]}" || return 0

    # Test seam: report the decision instead of spawning a watcher, so
    # the command matcher can be exercised without an X display.
    if [[ -n ${MAGPIE_GPG_TOUCH_DRY_RUN:-} ]]; then
        printf 'arm\n'
        return 0
    fi

    _enter_state create && _make_folder owners || return 0
    local id
    id="$(_owner_id "$session" "$tool")"
    _sweep_owners "$id"

    # One watcher per command, so that the end of one leaves its parallel
    # siblings watched. Only a harness that names no tool call gets one per
    # session, and there a second command rides along with the first.
    #
    # Written before that early return, not after it. The rider is the
    # command actually about to block, so it is the one the window
    # should name; the watcher already holds this id and reads the file
    # afresh each time it raises the window.
    _write_context "$id" "$cwd" "$command_text"
    if _read_registration "$id" && kill -0 "$_watcher_pid" 2>/dev/null; then
        # Without an answer from `ps` a live pid is taken for the watcher.
        local watcher=0
        _is_watcher "$_watcher_pid" || watcher=$?
        (( watcher == 1 )) || return 0
    fi

    # The watcher leads its own process group, so disarm can take down the
    # window it spawned with a single group kill.
    _set_session_launcher
    # The watcher is told whose it is. A hook exits the moment it has
    # spawned, so the process worth watching for is the harness itself:
    # if that goes, the disarm is never coming, and the watcher should
    # not wait out MAX_WAIT to find that out.
    local harness
    harness="$(_find_harness_pid)"
    # The harness starts the command as soon as this hook returns, so the
    # agent's connections are counted here rather than in the watcher --
    # see `_watch`. Only a command that authenticates over ssh needs it;
    # a signature is seen by its process.
    #
    # A sibling already waiting on the key is in that count. Once its touch
    # lands the count is back at this baseline, and this command, still
    # waiting for its own, would have no window. So the lowest count any
    # live sibling started from wins. Read after counting: a sibling whose
    # connection was counted had registered before its command started.
    local baseline="" slot lowest
    for slot in "${slots[@]}"; do
        if [[ $slot == auth ]]; then
            baseline="$(agent_socket_rows "$(agent_sockets)")"
            while read -r _ lowest; do
                [[ $lowest != - ]] && (( lowest < baseline )) && baseline=$lowest
            done < <(_live_session_contexts "$(_owner_id "$session")")
            break
        fi
    done
    # Where the harness will record a refusal, and how long that file is
    # already: only what comes after concerns this command.
    local transcript from=0
    transcript="$(_transcript_for "$payload")"
    [[ -n $transcript && -r $transcript ]] && from="$(wc -c <"$transcript" | tr -d ' ')"
    MAGPIE_GPG_TOUCH_PARENT=$harness \
    MAGPIE_GPG_TOUCH_BASELINE=$baseline \
    MAGPIE_GPG_TOUCH_CONTEXT=$id \
    MAGPIE_GPG_TOUCH_TRANSCRIPT=$transcript \
    MAGPIE_GPG_TOUCH_TRANSCRIPT_FROM=$from \
    MAGPIE_GPG_TOUCH_TOOL=$tool \
        _start_watcher
    _register "$id" "$harness" "$!" "$baseline"
}

# Start a watcher in the background, `$!`, with the MAGPIE_GPG_TOUCH_* variables
# the caller sets for it. It opens its own log.
_start_watcher() {
    PATH=$USER_PATH PERL5OPT="" PERL5LIB="" \
    MAGPIE_GPG_TOUCH_STARTED_IN=$START_DIR MAGPIE_GPG_TOUCH_LOG=1 \
        "${SESSION_LAUNCHER[@]}" "$SELF" _watch >/dev/null 2>&1 &
}

# ------------------------------------------------------------- disarm ---

disarm() {
    # The same payload the arm hook was given, read for the same ids. Only
    # when something is actually piped in: run by hand from a terminal
    # there is nobody to send EOF, and a disarm that hangs would hang the
    # tool call it belongs to.
    local payload="" session="" tool="" background=""
    if [[ ! -t 0 ]]; then
        payload="$(cat)"
        session="$(printf '%s' "$payload" | jq -r '.session_id // empty' 2>/dev/null)"
        tool="$(printf '%s' "$payload" | jq -r '.tool_use_id // empty' 2>/dev/null)"
        background="$(printf '%s' "$payload" | jq -r '.tool_response.backgroundTaskId? // empty' 2>/dev/null)"
    fi
    _enter_state || return 0

    # The command that ended, and none of its parallel siblings. A payload
    # that names no command ends everything the session armed.
    local id
    local -a ids
    id="$(_owner_id "$session" "$tool")"
    # A command sent to the background "ends" as it launches, before it has
    # asked for its touch, and no hook fires when it really ends. So its
    # watcher is told, and ends itself. The task id is what says so: a
    # command that only asked for the background may have been refused.
    if [[ -n $background && -n $tool ]] && _mark_background "$id"; then
        _sweep_owners "$id"
        return 0
    fi
    ids=("$id")
    if [[ -z $tool ]]; then
        while read -r id _; do
            ids+=("$id")
        done < <(_session_contexts "$id")
    fi
    for id in "${ids[@]}"; do
        _read_registration "$id" && _kill_watcher "$_watcher_pid"
    done
    # Unconditionally: an arm that wrote the context and then found the
    # session already watched left a file behind with no registration of its
    # own to hang it off.
    _forget "${ids[@]}"
    # Somebody else's crashed session is nobody's to wait for: swept here too.
    _cleanup_if_idle
}

# Whether the PreToolUse hook has armed a watcher for a command of *this*
# agent session and it is alive right now: owner and watcher both still
# running. The
# wrapper uses it to tell a tool-call command, which the hook covers, from
# a `!` command the user typed into the session, which no hook sees.
# Claude Code exports the session id to both (CLAUDE_CODE_SESSION_ID), and
# the hook registers under the same id, so another session's watcher never
# counts. Without a session id in the environment, any live hook-armed
# (`s-` or `h-`) watcher does -- never a wrapper's own `p-` one.
_hook_watcher_alive() {
    local session=${CLAUDE_CODE_SESSION_ID:-${CLAUDE_SESSION_ID:-}} id owner_state watcher_state
    _enter_state || return 1
    if [[ -n $session ]]; then
        [[ -n "$(_live_session_contexts "$(_owner_id "$session")")" ]]
        return
    fi
    _scan_owners
    while read -r id _ _ _ owner_state watcher_state; do
        case $id in s-*|h-*) ;; *) continue ;; esac
        [[ $owner_state == live && $watcher_state == live ]] && return 0
    done < <(printf '%s\n' "$_owners")
    return 1
}

# ------------------------------------------------------- signed object ---

# The slot an `ssh-keygen -Y sign` in "$@" asks: `fido` when the key it is
# given with `-f` is a FIDO2 (`sk-`) key, which wants a touch of its own on
# every signature, `auth` otherwise -- the key gpg-agent serves from the
# card's authentication slot.
_ssh_key_slot() {
    local key="" head=""
    while (( $# )); do
        if [[ $1 == -f && $# -ge 2 ]]; then key=$2; break; fi
        shift
    done
    [[ -n $key && -r $key ]] && head="$(head -c 64 "$key" 2>/dev/null)"
    if [[ $head == sk-* ]]; then printf 'fido\n'; else printf 'auth\n'; fi
}

# What git handed the signer, as `<kind>\t<detail>` for the window:
# `commit` and its subject, `tag` and its name, or `push` for a signed
# push certificate. The object is the text git is about to sign -- headers,
# a blank line, the message -- so the first non-empty line after the
# headers is the subject.
_object_summary() {
    local file=$1 first="" detail=""
    IFS= read -r first <"$file" 2>/dev/null || [[ -n $first ]] || return 0
    case $first in
        "tree "*)
            detail="$(awk 'body && NF { print; exit } /^$/ { body = 1 }' "$file" 2>/dev/null)"
            printf 'commit\t%s\n' "$(_flatten "$detail")"
            ;;
        "object "*)
            detail="$(sed -n 's/^tag //p' "$file" 2>/dev/null | head -n 1)"
            printf 'tag\t%s\n' "$(_flatten "$detail")"
            ;;
        "certificate version"*) printf 'push\t\n' ;;
    esac
}

# Reads all of stdin, then writes one line, `<kind>\t<detail>` as
# _object_summary finds them, or an empty one for anything else, and after it
# every byte it read. Nothing is written unless everything was read, and the
# status is 0 only when everything was written, or the reader wanted no more.
readonly READ_OBJECT='
    $SIG{PIPE} = "IGNORE";
    binmode STDIN;
    binmode STDOUT;
    my $data = "";
    while (1) {
        my $n = sysread STDIN, $data, 65536, length $data;
        if (!defined $n) { next if $! == 4; exit 1 }
        last unless $n;
    }
    my ($headers, $message) = split /\n\n/, $data, 2;
    my ($kind, $detail) = ("", "");
    if ($data =~ /^tree /) {
        $kind = "commit";
        $detail = $1 if defined $message && $message =~ /^([^\n]*\S[^\n]*)/m;
    } elsif ($data =~ /^object /) {
        $kind = "tag";
        $detail = $1 if $headers =~ /^tag ([^\n]*)/m;
    } elsif ($data =~ /^certificate version/) {
        $kind = "push";
    }
    my $out = ($kind ne "" ? "$kind\t" . substr($detail, 0, 4000) : "") . "\n" . $data;
    my $at = 0;
    while ($at < length $out) {
        my $n = syswrite STDOUT, $out, length($out) - $at, $at;
        if (!defined $n) { next if $! == 4; exit($! == 32 ? 0 : 1) }
        $at += $n;
    }
'

# Record the summary $2 of what context $1 signs, beside its context, in a
# process of its own. Best-effort, as the context is.
_write_signed() (
    [[ -n $1 && -n $2 ]] && _valid_id "$1" && _enter_state &&
        _make_folder context && _in_folder context _put "$1.object" "$2"
    exit 0
)

# Become the signer: the program and arguments in $2.... With an id in $1, say
# first which process that is, for the watcher of that context. That may fail,
# and the signer runs all the same.
_become_signer() {
    local id=$1 pid
    shift
    if [[ -n $id ]]; then
        # The parent of a child is the only thing that names this subshell in
        # every bash.
        pid="$(exec /bin/sh -c 'printf "%s\n" "$PPID"' </dev/null)"
        (_enter_state && _in_folder context _new_file "$id.signer" "$pid"$'\n')
    fi
    _exec_real "$@"
}

# Run signer $3, whose real program and arguments are in $4..., and return its
# status. What it signs is recorded for context $1, and its pid published for
# context $2; either may be empty.
#
# ssh-keygen is handed the object as a file of git's, its last argument, which is
# read in place. gpg reads it on stdin, which can be read only once: it is read
# into memory and passed on through a pipe, so it is never in a file that
# another process could write to. An input that was not read or not passed on
# whole fails the signature (status 1) rather than signing something other than
# what git sent. Anything else that goes wrong only costs the window its
# subject line.
_run_signer() {
    local subject=$1 publish=$2 program=$3 status=0
    local -a ended
    shift 3
    case $program in
        ssh-keygen)
            [[ -f ${!#} && -r ${!#} ]] && _write_signed "$subject" "$(_object_summary "${!#}")"
            ;;
        gpg|gpg2)
            if [[ ! -t 0 ]] && command -v perl >/dev/null; then
                PERL5OPT="" PERL5LIB="" perl -e "$READ_OBJECT" | (
                    IFS= read -r summary || exit 1
                    if [[ $summary == *$'\t'* ]]; then
                        _write_signed "$subject" "${summary%%$'\t'*}"$'\t'"$(_flatten "${summary#*$'\t'}")"
                    fi
                    _become_signer "$publish" "$@"
                )
                ended=("${PIPESTATUS[@]}")
                if (( ended[0] != 0 )); then
                    printf '%s: could not pass on what git asked %s to sign\n' "${0##*/}" "$program" >&2
                    return 1
                fi
                return "${ended[1]}"
            fi
            ;;
    esac
    (_become_signer "$publish" "$@") || status=$?
    return "$status"
}

# --------------------------------------------------------------- wrap ---

# `wrap PROGRAM [ARGS...]` runs PROGRAM with a watcher alive for exactly as
# long as it runs, and exits with PROGRAM's status. This is the entry point
# for git itself rather than for a Claude Code hook: git names the program
# it signs with (`gpg.program`, `gpg.ssh.program`) and the one it reaches
# an ssh remote with (`core.sshCommand`), so pointing those at this
# wrapper covers every commit, tag, rebase, pull and push from any
# terminal -- no git hook type sits at the right moment for either
# (commit-msg/post-commit bracket only `git commit`; pre-push runs after
# ssh has already authenticated).
#
#   git config --global gpg.ssh.program  ~/.claude/scripts/gpg-touch-wrap-ssh-keygen
#   git config --global core.sshCommand "~/.claude/scripts/gpg-touch-overlay.sh wrap ssh"
#
# `gpg.ssh.program` is exec'd as one path, not shell-split, so it needs an
# argument-free entry: a symlink named `gpg-touch-wrap-<program>` to this
# script wraps <program> (see the basename dispatch at the bottom).
#
# Never two windows for one signature. Inside an agent session (Claude
# Code sets CLAUDECODE=1) the hook has armed a watcher already and the
# wrapper only runs the program; outside one, a watcher somebody else
# armed -- the pid file says so -- is left alone and not torn down here.
#
# The wrapper stays in the caller's directory, where the program runs, so what
# it does in the state folder it does in subshells.
wrap() {
    local program=$1; shift
    local real="" candidate
    # The real program: first match on PATH that is not this script under
    # another name. `type -aP` and not `command -v -a`: bash's `command`
    # has no -a, so that spelling only ever printed a usage error, left
    # every candidate unseen and fell through to the name-only fallback
    # below -- harmless while this script was never on PATH, fatal once
    # a shim puts it there.
    while IFS= read -r candidate; do
        [[ "$(readlink -f "$candidate" 2>/dev/null)" == "$SELF" ]] && continue
        real=$candidate; break
    done < <(PATH=$USER_PATH; type -aP "$program" 2>/dev/null || true)
    # No fallback to the bare name. A shim is on PATH *as* that name, so
    # exec'ing it re-enters this script forever: a hung terminal, no
    # window, no message, and a load average that climbs until someone
    # goes looking. 127 is what a missing program exits with anyway.
    if [[ -z $real ]]; then
        printf '%s: no %s found on PATH behind this wrapper\n' \
            "${0##*/}" "$program" >&2
        exit 127
    fi

    # Which invocations reach the key. A signing program is also git's
    # verifier (`git log --show-signature` runs `ssh-keygen -Y verify`
    # per commit, `gpg --verify` likewise), and those never touch the
    # key: straight through, no watcher, no display probe.
    local signer=""
    case "${program##*/}" in
        ssh-keygen) [[ ${1:-} == -Y && ${2:-} == sign ]] && signer=1 || _exec_real "$real" "$@" ;;
        gpg|gpg2)
            if [[ " $* " == *" -bsau "* ]]; then
                signer=1
            else
                _verify_with_trust_copy "$real" "$@"
                _exec_real "$real" "$@"
            fi ;;
    esac

    # The card slot this program waits on: gpg signs with `sig`, everything
    # ssh -- the transport and `ssh-keygen -Y sign` alike -- asks `aut`,
    # unless the key is a FIDO2 one, which asks for its own touch.
    local -a slots=(auth)
    case "${program##*/}" in
        gpg|gpg2)   slots=(sign) ;;
        ssh-keygen) slots=("$(_ssh_key_slot "$@")") ;;
    esac

    # Inside an agent session the hook is usually in charge: it armed a
    # watcher outside the sandbox before this command started, and it
    # will tear that one down, so the wrapper stands aside -- one watcher,
    # one window. But CLAUDECODE=1 is also set for commands the *user*
    # runs in the session with the `!` prefix, and those are not tool
    # calls: no PreToolUse hook fires, nothing is armed, and standing
    # aside left the signature blocked on a touch with no window at all.
    # So stand aside only when a hook-armed watcher is actually alive.
    # It still tells that watcher what is being signed, so the window can
    # name the commit rather than the command that led to it. The tool call
    # is not in this process's environment, so with several commands armed
    # there is no telling which one signs, and none is told: a window
    # naming the command beats one with another command's commit on it.
    if [[ -n ${CLAUDECODE:-} ]] && (_hook_watcher_alive); then
        local session=${CLAUDE_CODE_SESSION_ID:-${CLAUDE_SESSION_ID:-}}
        if [[ -n $signer && -n $session ]]; then
            local armed
            armed="$(_enter_state && _live_session_contexts "$(_owner_id "$session")")"
            [[ $armed == *$'\n'* ]] && armed=""
            armed=${armed%% *}
            _run_signer "$armed" "" "${program##*/}" "$real" "$@"
            exit $?
        fi
        _exec_real "$real" "$@"
    fi

    # Nothing to watch for on a card whose slot for this program never
    # asks for a touch.
    (touch_may_be_needed "${slots[@]}") || _exec_real "$real" "$@"

    # Test seam, as in arm: no display, but the watcher's trace is
    # still worth having.
    if [[ -z ${MAGPIE_GPG_TOUCH_DRY_RUN:-} ]]; then
        _gui_available || _exec_real "$real" "$@"
    fi

    # This wrapper is its own signing context and gets its own watcher,
    # whatever else is running. Reusing a watcher somebody else started
    # was the old behaviour, and it made a terminal signature's window
    # depend on an unrelated session's disarm: when that session's
    # command ended, the window this signature needed went with it.
    # Keyed by this wrapper's own pid: it is the owner, and it is alive
    # for exactly as long as the signature it is wrapping.
    #
    # What the window will name goes first. `$PWD` is the right directory here
    # and not in `arm`: this wrapper *is* the command's process, sitting in
    # the shell's own directory, whereas the hook runs beside the
    # command rather than in it.
    #
    # Without a usable state folder: sign without the overlay.
    local id="p-$$"
    (
        _enter_state create && _make_folder owners || exit 1
        _sweep_owners "$id"
        _write_context "$id" "$START_DIR" "$program${*:+ $*}"
    ) || _exec_real "$real" "$@"
    _set_session_launcher
    # A signer is watched through its own lifetime and needs no count of
    # the agent's connections. An ssh transport has nothing else to go
    # by, so the count is taken here, before the program below can open
    # its own connection -- see `_watch`.
    local baseline=""
    [[ -n $signer ]] || baseline="$(agent_socket_rows "$(agent_sockets)")"
    # The watcher is told whose it is, and leaves on its own once this
    # wrapper is gone -- however that happened. The kill in the trap
    # below is the fast path; the parent check is the one that cannot be
    # raced or skipped.
    MAGPIE_GPG_TOUCH_WRAPPED_SIGNER=$signer \
    MAGPIE_GPG_TOUCH_PARENT=$$ \
    MAGPIE_GPG_TOUCH_BASELINE=$baseline \
    MAGPIE_GPG_TOUCH_CONTEXT=$id \
        _start_watcher
    WRAP_WATCHER=$!
    WRAP_ID=$id
    trap _wrap_done EXIT
    (_enter_state && _register "$id" "$$" "$WRAP_WATCHER")
    # The wrapped program is handed its own registration, so a signing
    # program that wants to know what is watching it -- and the tests --
    # can read it without guessing at pids.
    export MAGPIE_GPG_TOUCH_REGISTRATION="$RUNTIME_DIR/owners/$id"

    local status=0
    if [[ -n $signer ]]; then
        _run_signer "$id" "$id" "${program##*/}" "$real" "$@" || status=$?
    else
        PATH=$USER_PATH "$real" "$@" || status=$?
    fi
    return "$status"
}

# gpg opens its trust database for writing even to check a signature, and
# under a sandbox that only lets it be read it stops with "can't open
# trustdb.gpg: Operation not permitted". So where the file can be read but
# not opened for writing, `--verify` gets a private copy, removed when gpg
# returns: the same trust, and no write access to the real file. Returns, and
# the caller runs gpg as usual, in every other case.
_verify_with_trust_copy() {
    local word verify="" db=${GNUPGHOME:-$HOME/.gnupg}/trustdb.gpg copy status=0
    for word in "${@:2}"; do
        case $word in
            --verify) verify=1 ;;
            --homedir|--homedir=*|--trustdb-name|--trustdb-name=*) return 0 ;;
        esac
    done
    [[ -n $verify && -f $db && -r $db ]] || return 0
    ( : <>"$db" ) 2>/dev/null && return 0
    copy=$(umask 077; mktemp "${TMPDIR:-/tmp}/magpie-trustdb.XXXXXX" 2>/dev/null) || return 0
    # shellcheck disable=SC2064  # the name is fixed now, when the trap is set
    trap "rm -f -- $(printf '%q' "$copy")" EXIT
    cat -- "$db" > "$copy" 2>/dev/null || return 0
    PATH=$USER_PATH "$1" --no-auto-check-trustdb --trustdb-name "$copy" "${@:2}" || status=$?
    exit "$status"
}

# Become the real program, in $@, with the caller's own PATH.
_exec_real() {
    PATH=$USER_PATH
    exec "$@"
}

# Whatever ends the wrapper -- the program returning, or a signal
# from git or the terminal -- takes down this wrapper's own watcher
# and its own registration, and nobody else's: the group for any
# window it spawned, the pid itself for a watcher too young to have
# called setsid (a signature that returns in milliseconds ends
# before it has).
WRAP_WATCHER=""
WRAP_ID=""
_wrap_done() {
    kill -- -"$WRAP_WATCHER" "$WRAP_WATCHER" 2>/dev/null
    _enter_state || return 0
    _forget "$WRAP_ID"
    _cleanup_if_idle
}

# ------------------------------------------------------------ watcher ---

overlay_pid=""
reshow_at=0
# The signers the window on screen was drawn for, so a dismissal names the
# signature that was asked about, not one a rebase started after it.
overlay_signers=""

# The signer processes of the signature being dismissed: the wrapped
# program's when `wrap` spawned this watcher, every gpg and ssh-keygen
# that signs otherwise (`signing_pids`). Empty for an ssh authentication,
# which has no signer process. This user's only: another user's gpg asks
# another key, and `kill -0` on its pid fails with EPERM, which would read
# as the signature having ended.
signer_pids() {
    if [[ -n ${MAGPIE_GPG_TOUCH_WRAPPED_SIGNER:-} && -n ${MAGPIE_GPG_TOUCH_PARENT:-} ]]; then
        local pid=""
        if [[ -n $WATCH_ID ]] && _plain_file "./context/$WATCH_ID.signer"; then
            read -r pid < <(_in_folder context _file_text "$WATCH_ID.signer") || true
            if [[ $pid =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
                printf '%s\n' "$pid"
                return 0
            fi
        fi
        # A missing or failed publication costs an extra reminder, never
        # an empty authentication marker that could hide another touch.
        printf '%s\n' "$MAGPIE_GPG_TOUCH_PARENT"
        return 0
    fi
    signing_pids
}

# Whether the recorded dismissal still answers a signature in flight. The
# marker names the signer pids the window was drawn for, which can include
# an unrelated long-lived gpg (a `gpg --card-edit`, say). It holds:
#   - while every pid it names is alive, so it ends with its own signer;
#   - while no signer it does not name runs: one started since, in this
#     session or another, is a new signature waiting on the key;
#   - for DISMISS_TTL_MIN at most, so a named bystander cannot keep it.
#     A signature still waiting after that gets its window back.
# An ssh authentication has no signer to name, so its marker names none.
# The first signer after it is the next signature, and removes it, so it
# cannot come back to cover a later authentication.
dismissal_holds() {
    _plain_file ./dismissed || return 1
    local pid text any=0 named=" "
    text="$(_file_text dismissed)" || return 1
    while read -r pid; do
        [[ $pid =~ ^[0-9]+$ ]] || continue
        any=1
        kill -0 "$pid" 2>/dev/null || return 1
        named+="$pid "
    done < <(printf '%s\n' "$text")
    if (( any )); then
        while read -r pid; do
            [[ -z $pid || $named == *" $pid "* ]] || return 1
        done < <(signer_pids)
    elif [[ -n "$(signer_pids)" ]]; then
        rm -f ./dismissed 2>/dev/null
        return 1
    fi
    [[ -n "$(find ./dismissed -prune -mmin -"$DISMISS_TTL_MIN" 2>/dev/null)" ]]
}

# Raise the window and keep it above the others. Backgrounded: it polls
# for the window to map, which must not hold up the watcher's own loop.
raise_overlay() {
    # EWMH hints and wmctrl are an X11 affair; the Tk window raises itself.
    [[ $PLATFORM == Darwin ]] && return 0

    local i
    for (( i = 0; i < 15; i++ )); do
        if wmctrl -l 2>/dev/null | grep -Fq -- "$TITLE"; then
            wmctrl -F -r "$TITLE" -b add,above 2>/dev/null || true
            wmctrl -F -a "$TITLE" 2>/dev/null || true
            return 0
        fi
        sleep 0.2
    done
}

show_overlay() {
    # Dismissed, by this watcher or another: one touch, one decision.
    dismissal_holds && return 0
    if [[ -n $overlay_pid ]]; then
        # Still up: nothing to do.
        if kill -0 "$overlay_pid" 2>/dev/null; then
            return 0
        fi
        # Gone without us killing it. Only a window the operator answered
        # exits 0; anything else closed unanswered and is shown again.
        local status=0
        wait "$overlay_pid" 2>/dev/null || status=$?
        overlay_pid=""
        if (( status == 0 )); then
            # Published before the lease is let go, and in one rename, so a
            # watcher that takes the lease next already sees the dismissal.
            _put dismissed "$overlay_signers"
            _lease_release
        else
            # Kept through the delay: let go, it would hand the screen to
            # another watcher with no delay of its own, and the window
            # would take the keyboard straight back.
            reshow_at=$(( SECONDS + RESHOW_DELAY ))
        fi
        return 0
    fi
    (( SECONDS < reshow_at )) && return 0
    # Watchers are per owner, so without the lease two of them would
    # draw two windows for the same touch. Losing it is the normal case
    # and means somebody else's window is already up. Still held from an
    # unanswered close, it is this watcher's to reuse.
    _lease_held || _lease_acquire || return 0
    # The holder before us may have recorded a dismissal just before it let
    # the lease go.
    if dismissal_holds; then
        _lease_release
        return 0
    fi
    overlay_signers="$(signer_pids)"
    # Read here rather than at arm time: the file is what carries a
    # second command in the same session, and this is the last moment
    # before the window is drawn. A missing or unreadable file leaves
    # both empty and the window drops the two lines.
    local cwd="" command="" signed=""
    if [[ -n $WATCH_ID ]] && _plain_file "./context/$WATCH_ID"; then
        { read -r cwd; read -r command; } < <(_in_folder context _file_text "$WATCH_ID") || true
    fi
    # What the signing wrapper saw git hand the signer, when it did: the
    # window names that commit or tag rather than the command around it.
    if [[ -n $WATCH_ID ]] && _plain_file "./context/$WATCH_ID.object"; then
        IFS= read -r signed < <(_in_folder context _file_text "$WATCH_ID.object") || true
    fi
    # Test seam: a command to run instead of the real window, so how the
    # watcher treats each way a window can close is testable without one.
    local -a window=("$SELF" _overlay)
    [[ -n ${MAGPIE_GPG_TOUCH_OVERLAY:-} ]] && window=("$MAGPIE_GPG_TOUCH_OVERLAY")
    PATH=$USER_PATH \
    MAGPIE_GPG_TOUCH_CWD="$cwd" MAGPIE_GPG_TOUCH_COMMAND="$command" \
    MAGPIE_GPG_TOUCH_SIGNED="$signed" \
        "${window[@]}" &
    overlay_pid=$!
    raise_overlay &
}

hide_overlay() {
    if [[ -z $overlay_pid ]]; then
        _lease_release
        return 0
    fi
    kill "$overlay_pid" 2>/dev/null || true
    overlay_pid=""
    _lease_release
}

_watch() {
    # Everything below stands in the state folder.
    _enter_state create || return 0
    _debugging && [[ ${MAGPIE_GPG_TOUCH_LOG:-} == 1 ]] && _open_log _watch

    # A trapped signal alone does not end a bash loop — the handler runs
    # and the loop goes on — so disarm's kill has to be turned into an
    # exit here, or the watcher would live out MAX_WAIT after the command
    # it was armed for is long done.
    trap 'hide_overlay' EXIT
    trap 'hide_overlay; exit 0' INT TERM

    # The loop itself is silent, so a log is only worth having as a trace.
    _debugging && set -x

    local i blocked=0 saw_operation=0 sockets baseline rows dismissed
    local in_flight=0 background_until=""

    # scdaemon's log, when it is configured and live, says exactly when the
    # card holds a request -- see `scd_log`. Read from here on: what came
    # before belongs to operations already answered. The probe takes up to
    # a second, which the request it waits for spends in the log, not lost.
    local scd="" scd_offset=0 scd_state="" scd_probed=0 key_pin=0
    scd="$(scd_log)"
    [[ -n $scd ]] && ! scd_log_live "$scd" && scd=""

    # Connections to the agent that already exist are somebody else's —
    # a stuck client, a session in another terminal — and are not what
    # this command is waiting for. Only ones that appear from here on
    # count.
    #
    # "Here" is before the command starts, so whoever starts the watcher
    # takes the count and hands it over. Counting in here instead raced
    # the command: this watcher runs in the background, and on a loaded
    # host its first `lsof` can finish after ssh has already connected.
    # That count then includes the very connection it waits for, the
    # count never rises above it, and the touch blocks with no window.
    # A watcher started without one, as the tests start it, counts here.
    sockets="$(agent_sockets)"
    if [[ ${MAGPIE_GPG_TOUCH_BASELINE:-} =~ ^[0-9]+$ ]]; then
        baseline=$MAGPIE_GPG_TOUCH_BASELINE
    else
        baseline="$(agent_socket_rows "$sockets")"
    fi

    local transcript=${MAGPIE_GPG_TOUCH_TRANSCRIPT:-} tool=${MAGPIE_GPG_TOUCH_TOOL:-}
    local from=${MAGPIE_GPG_TOUCH_TRANSCRIPT_FROM:-0}

    # Live until disarm, or MAX_WAIT if that never comes: counted in
    # seconds, since a poll that runs `lsof` takes longer than POLL. A
    # signature ending is not the end of the watch — see the header. Between
    # signatures the window comes down and the block count starts over.
    local until=$(( SECONDS + MAX_WAIT ))
    for (( i = 0; SECONDS < until; i++ )); do
        # The command was refused, so whatever is signing is not it. Asked
        # about once a second.
        if (( i % 5 == 0 )) && _refused "$transcript" "$from" "$tool"; then
            break
        fi
        # Disarmed: see _still_registered.
        _still_registered || break
        # Spawned by `wrap`: the wrapper's exit is the end of the watch,
        # whether or not its trap got to send a signal.
        if [[ -n ${MAGPIE_GPG_TOUCH_PARENT:-} ]] && ! kill -0 "$MAGPIE_GPG_TOUCH_PARENT" 2>/dev/null; then
            break
        fi
        # The command went to the background: see `disarm`. No hook is
        # coming, so the watch ends here -- but never under an operation
        # still waiting on the key, or on its PIN.
        if [[ -z $background_until && -n $WATCH_ID && -e ./context/$WATCH_ID.background ]]; then
            background_until=$(( SECONDS + BACKGROUND_WAIT ))
        fi
        if [[ -n $background_until ]] && (( ! in_flight && SECONDS >= background_until )); then
            break
        fi
        # `signing_in_flight` is O(1) under `wrap` -- the watcher's own
        # existence is the answer -- while `agent_socket_rows` shells out to
        # `lsof -U -n`, which enumerates every unix socket on the machine and
        # on a loaded host can take longer than the signature it is meant to
        # observe. Asking the cheap question first keeps the expensive one out
        # of the hot loop entirely on the wrapped path; polling it first cost
        # the overlay the whole window on a busy machine, so it never appeared.
        #
        # With scdaemon's log none of that is asked: a request the card holds
        # is the operation, and an open PIN inquiry is the PIN prompt.
        key_pin=0
        if [[ -n $scd ]]; then
            _scd_advance "$scd"
            [[ $scd_state == *:p* ]] && key_pin=1
        fi
        if { [[ -n $scd ]] && [[ $scd_state == *:[cp]* ]]; } ||
           { [[ -z $scd ]] && { signing_in_flight || { rows="$(agent_socket_rows "$sockets")"; (( rows > baseline )); }; }; }; then
            saw_operation=1
            in_flight=1
            if (( key_pin )) || pinentry_up; then
                # The PIN prompt owns the screen; the signature is still
                # the same one, so a dismissal of it stands.
                blocked=0
                hide_overlay
            else
                blocked=$(( blocked + 1 ))
                (( blocked >= SHOW_DELAY )) && show_overlay
            fi
        else
            blocked=0
            in_flight=0
            hide_overlay
            # An empty dismissal answered the authentication that ended,
            # not another one starting within the TTL. The existing lease
            # protects the check and removal from a concurrent signer
            # publishing a nonempty dismissal. Leave those markers alone.
            # Only the ending this watcher saw counts: the marker is one
            # per host but the baseline is this watcher's own, so a
            # watcher armed while another's authentication is in flight
            # is idle from its first poll and must not clear a dismissal
            # that authentication still holds. The flag stays set while the
            # lease is busy, so the check is retried on the next idle poll.
            if (( saw_operation )); then
                if ! _plain_file ./dismissed; then
                    saw_operation=0
                elif _lease_acquire; then
                    if dismissed="$(_file_text dismissed)" && [[ -z $dismissed ]]; then
                        rm -f ./dismissed 2>/dev/null
                    fi
                    _lease_release
                    saw_operation=0
                fi
            fi
            # Nothing is signing here: a window that closed unanswered was
            # for the signature that just ended.
            reshow_at=0
        fi
        sleep "$POLL"
    done
    hide_overlay
    _end_own_watch
}

# Resolve an interpreter that can actually import gi, printing it on
# stdout. `python3` alone is not a reliable probe: a Homebrew, pyenv or
# asdf python ahead of the system one on PATH has no PyGObject, while a
# distro's python3-gi is bound to /usr/bin/python3. Probing only the
# PATH python on such a machine reports "no PyGObject" while a perfectly
# good gi sits one path away, and the full-screen overlay silently
# degrades to the zenity box.
#
# The PATH one is never taken from a directory the session can write, such as
# a project's virtualenv: see _find_command.
_gi_python() {
    local py
    for py in "$(_find_command python3)" /usr/bin/python3; do
        [[ -x $py ]] || continue
        # Isolated (-I) from /, so the probe's result does not depend on
        # the working directory.
        if (cd / && "$py" -I -c 'import gi') >/dev/null 2>&1; then
            printf '%s\n' "$py"
            return 0
        fi
    done
    return 1
}

# The same probe for the macOS window's toolkit, and it has to go two
# steps further than importing. A uv, pyenv or Homebrew python commonly
# ships the tkinter module while the Tcl/Tk behind it is missing or
# unfindable, so the import succeeds and the first Tk() call dies with
# "Tcl wasn't installed properly"; only starting a Tk instance tells the
# two apart — withdrawn and destroyed at once, so the probe never puts
# anything on screen. And Tk 8.5, which is what the python in Apple's
# Command Line Tools carries, starts fine and then does not reliably
# show a borderless translucent window at all — or hangs setting it
# up — so the probe also insists on 8.6.
#
# Each candidate is probed and reported by its resolved path. Tcl looks
# for init.tcl relative to the executable it was started as and does not
# follow symlinks, so the `python3` symlink uv or pyenv puts on PATH fails
# the probe while the interpreter it points at passes it.
#
# The usual homes are listed by absolute path as well as the `python3`
# _find_command takes from PATH: this runs from a Claude Code hook, whose environment is the
# harness's own and need not carry the shell's PATH — a uv python only
# reachable through `~/.local/bin` on PATH would otherwise be invisible
# here, and the probe would settle on the system python that cannot draw.
_tk_python() {
    local py real
    for py in "$(_find_command python3)" "$HOME/.local/bin/python3" "$HOME/.pyenv/shims/python3" \
              /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        [[ -x $py ]] || continue
        real="$(readlink -f "$py" 2>/dev/null)" || continue
        [[ -n $real ]] || continue
        # Isolated (-I) from /, so the probe's result does not depend on
        # the working directory.
        if (cd / && "$real" -I -c 'import sys, tkinter
t = tkinter.Tk(); t.withdraw()
ok = tuple(int(p) for p in t.tk.call("info", "patchlevel").split(".")[:2]) >= (8, 6)
t.destroy(); sys.exit(0 if ok else 1)') >/dev/null 2>&1; then
            printf '%s\n' "$real"
            return 0
        fi
    done
    return 1
}

# The zenity box's line for what the touch is for, when no python can run
# the describer the two toolkit windows use (gpg-touch-overlay-describe.py).
# Coarser than that -- no branch, no remote URL -- but the same rule: what
# is happening, never the command itself, which in an agent session is a
# `cd` chain, a heredoc and a pipe.
_coarse_operation() {
    local command=$1 signed=$2 kind detail
    if [[ -n $signed ]]; then
        kind=${signed%%$'\t'*}
        detail=${signed#*$'\t'}
        case $kind in
            commit) printf 'Sign commit "%s"\n' "$detail"; return 0 ;;
            tag)    printf 'Sign tag %s\n' "$detail"; return 0 ;;
            push)   printf 'Sign the push certificate\n'; return 0 ;;
        esac
    fi
    [[ -n $command ]] || return 0
    # Every operation, in order, each once: naming only the first of
    # `git commit && git push` would put "Sign a commit" over the push's touch.
    local word line seen=""
    local -a lines=()
    while IFS= read -r word; do
        case $word in
            commit)                         line="Sign a commit" ;;
            tag)                            line="Sign a tag" ;;
            merge|rebase|revert|cherry-pick|am) line="Sign the commits git writes" ;;
            push|send-pack|vetted-op-git)   line="Push to a remote" ;;
            pull|fetch|fetch-pack|clone)    line="Fetch from a remote" ;;
            gpg|gpg2|ssh-keygen)            line="Sign with your security key" ;;
            ssh|scp|sftp|sshfs|rsync)       line="Open an ssh connection" ;;
            *)                              line="A git operation is waiting for your security key" ;;
        esac
        [[ $seen == *"|$line|"* ]] && continue
        seen+="|$line|"
        lines+=("$line")
    done < <(printf '%s' "$command" | grep -oE "$KEY_PATTERN" |
             sed -E 's/[[:space:];&|)`"'"'"']+$//; s/.*[[:space:]/]//')
    case ${#lines[@]} in
        0) ;;
        1) printf '%s\n' "${lines[0]}" ;;
        *) printf '%s operations: %s\n' "${#lines[@]}" "$(printf '%s; then ' "${lines[@]}" | sed 's/; then $//')" ;;
    esac
}

# The window is exec'd so this pid *is* the window: one kill closes it,
# with no orphaned child left drawing on the screen.
#
# The GTK overlay dims the whole desktop the way the pinentry PIN prompt
# does. zenity is the fallback for a machine without PyGObject — a small
# dialog, but better than a silent block.
_overlay() {
    local py
    # The window's own complaints — a toolkit that cannot reach the
    # display, say — are the one thing a log is for. A watcher that logs hands
    # its log down; a window started by hand opens its own.
    if ! _debugging; then
        exec >/dev/null 2>&1
    else
        if [[ -z ${MAGPIE_GPG_TOUCH_LOG:-} ]]; then
            if _enter_state; then _open_log _overlay; else exec >/dev/null 2>&1; fi
        fi
        # The environment the window is drawn from — a hook's, not the
        # terminal's — is usually the whole question. A fixed list of
        # names only, never a pattern: the display and session variables
        # the window depends on, and the three harness variables this
        # script reads to tell whose signature it is. Nothing else from
        # the environment reaches the log. PATH is the caller's, where the
        # window's python is looked for.
        printf 'overlay env: '
        local name value
        for name in CLAUDECODE CLAUDE_CODE_SESSION_ID CLAUDE_SESSION_ID \
                    DISPLAY HOME LANG MAGPIE_GPG_TOUCH_COMMAND \
                    MAGPIE_GPG_TOUCH_CWD PATH SHELL SSH_AUTH_SOCK TERM \
                    TMPDIR USER WAYLAND_DISPLAY XPC_SERVICE_NAME \
                    __CFBundleIdentifier; do
            [[ -n ${!name+set} ]] || continue
            value=${!name}
            [[ $name == PATH ]] && value=$USER_PATH
            printf '%s=%s ' "$name" "${value//$'\n'/ }"
        done
        printf '\n'
    fi
    # From /, as the probes are: a `python3` that a version manager put in its
    # place picks the interpreter by files in the current folder, which may be
    # the state folder.
    builtin cd /
    # The two toolkit windows read MAGPIE_GPG_TOUCH_CWD / _COMMAND from
    # the environment they are exec'd with; only zenity, which takes one
    # string, has to have them spliced into its text here.
    # A window that cannot be drawn did not get an answer either, so it
    # must not read as a dismissal to the watcher.
    if [[ $PLATFORM == Darwin ]]; then
        py="$(_tk_python)" || return "$OVERLAY_UNANSWERED"
        exec "$py" -I "$OVERLAY_WINDOW_MACOS"
    fi
    if py="$(_gi_python)"; then
        exec "$py" -I "$OVERLAY_WINDOW"
    fi
    local body="$BODY" operation
    operation="$(_coarse_operation "${MAGPIE_GPG_TOUCH_COMMAND:-}" "${MAGPIE_GPG_TOUCH_SIGNED:-}")"
    if [[ -n $operation ]]; then
        # Pango markup, as the rest of BODY is, so the text has to be
        # escaped: a commit subject can hold `&`, `<` and `>`, which are
        # otherwise an unterminated entity and zenity renders the raw
        # markup instead of the text.
        body+=$'\n\n'"<b>$(printf '%s' "$operation" |
            sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g')</b>"
        [[ -n ${MAGPIE_GPG_TOUCH_CWD:-} ]] &&
            body+=$'\n'"in ${MAGPIE_GPG_TOUCH_CWD/#$HOME/\~}"
    fi
    # zenity reports Esc and closing the dialog as 1: both answer it, the
    # same as the button. Anything else is a dialog that never showed. It is
    # not exec'd, so the status can be translated; the watcher's kill lands
    # on this shell instead, and is passed on so no dialog outlives it.
    # The trap goes in first: a kill landing between the fork and the
    # assignment still finds the dialog through $!, and one landing before
    # the fork finds nothing to kill.
    zenity_pid=""
    trap 'zenity_pid="${zenity_pid:-$!}"; [[ -n $zenity_pid ]] && kill "$zenity_pid" 2>/dev/null; wait 2>/dev/null; exit 0' TERM INT HUP
    zenity --warning --title="$TITLE" --width=560 --text="$body" &
    zenity_pid=$!
    local status=0
    wait "$zenity_pid" || status=$?
    trap - TERM INT HUP
    (( status == 0 || status == 1 )) && return 0
    return "$OVERLAY_UNANSWERED"
}

# A PreToolUse hook's exit status is a verdict on the command about to
# run, so arm and disarm end 0 whatever their own plumbing did — a missing
# python or an unwritable runtime dir must never block a commit. The
# probes below are internal and report their real status, which is what
# the callers above and the tests read them for.
# A symlink named `gpg-touch-wrap-<program>` is the argument-free form of
# `wrap <program>` that `gpg.ssh.program` / `gpg.program` need.
_name="${0##*/}"
if [[ $_name == gpg-touch-wrap-?* ]]; then
    wrap "${_name#gpg-touch-wrap-}" "$@"
    exit $?
fi

# The same dispatch under the program's own name, which is what a bare
# `ssh` typed in a terminal needs: git can be told to call a wrapper
# (`gpg.ssh.program`, `core.sshCommand`), a person cannot, so the only
# thing that can put the wrapper in front of them is PATH. A shim
# directory early on PATH holds symlinks named `ssh`, `scp`, `sftp`,
# `rsync`; `wrap` skips any PATH candidate that resolves back to this
# script, so the shim finds the real program behind itself. Restricted
# to the key commands on purpose -- a symlink named anything else is a
# mistake, and exec'ing what is behind it would hide that mistake for
# as long as the link lived.
if [[ $_name =~ ^(${KEY_COMMANDS})$ ]]; then
    wrap "$_name" "$@"
    exit $?
fi

case "${1:-}" in
    arm)      arm; exit 0 ;;
    wrap)     shift; wrap "$@"; exit $? ;;
    disarm)   disarm; exit 0 ;;
    _watch)   _watch; exit 0 ;;
    _overlay) _overlay ;;
    _gi_python) _gi_python ;;
    _tk_python) _tk_python ;;
    _gui_available) _gui_available ;;
    # Test seam: report where state would be kept, so the fallback can be
    # asserted against the script's own value rather than a copy of it.
    _runtime_dir) printf '%s\n' "$RUNTIME_DIR"; exit 0 ;;
    # Test seams: the two transformations every command goes through
    # before it can be put on screen, exercised without a display.
    _flatten) _flatten "${2:-}"; printf '\n'; exit 0 ;;
    _scrub)   _scrub "${2:-}"; printf '\n'; exit 0 ;;
    _coarse_operation) _coarse_operation "${2:-}" "${3:-}"; exit 0 ;;
    _signing_in_flight) signing_in_flight ;;
    _signing_args) shift; _signing_args "$@" ;;
    _scd_log) scd_log ;;
    # Test seam: the state after reading log $2 from byte $3 with state $4.
    _scd_advance)
        scd_offset=${3:-0} scd_state=${4:-} scd_probed=0
        _scd_advance "${2:-}"
        printf '%s\n%s\n%s\n' "$scd_offset" "$scd_probed" "$scd_state"
        exit 0
        ;;
    _scd_log_live) scd_log_live "${2:-}" ;;
    _dismissal_holds) _enter_state && dismissal_holds ;;
    _touch_may_be_needed) touch_may_be_needed ;;
    _agent_sockets) agent_sockets ;;
    _agent_socket_rows) agent_socket_rows "$(printf '%s\n' "${@:2}")" ;;
    _spawn_session) shift; _set_session_launcher; exec "${SESSION_LAUNCHER[@]}" "$@" ;;
    # Test seam: race two of these and exactly one may print "held". With `-`
    # the winner keeps the lease until its input ends.
    _lease-probe)
        if _enter_state create && _lease_acquire; then
            printf 'held\n'
            if [[ ${2:-} == - ]]; then cat >/dev/null; else sleep "${2:-0}"; fi
            _lease_release
        else
            printf 'taken\n'
        fi
        exit 0
        ;;
    *)
        printf '%s: expected arm|disarm|wrap, got "%s"\n' "${0##*/}" "${1:-}" >&2
        exit 2
        ;;
esac
