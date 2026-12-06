#!/usr/bin/env bash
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
#
# verified-copy.sh — copy a framework file or directory out of a Magpie
# checkout into the user scope, only when the checkout's copy is exactly
# upstream `main`.
#
#   verified-copy.sh [--mode MODE] [--upstream URL] [--branch NAME] \
#       <checkout> <path> <destination>
#   verified-copy.sh --check [--upstream URL] [--branch NAME] <checkout> <path>
#
# <path> is relative to the checkout root: a file (for example
# tools/agent-isolation/claude-term-bg.sh) or a directory (for example
# tools/container-gateway/src/container_gateway). Before anything is copied:
#
#   1. <checkout> must be the top level of a git work tree (it holds `.git`),
#      and not under ~/.cache/apache-magpie/framework/ (the marketplace
#      install's writable copy of the plugin's tools).
#   2. <branch> (default `main`) is fetched from <upstream> (default
#      https://github.com/apache/magpie.git) into a new, empty repository.
#   3. The files under <path> in the checkout must be exactly the files under
#      <path> in the fetched commit, with the same content: no modified,
#      missing or extra file (an untracked or ignored one, a `__pycache__`
#      included), and no symbolic link or submodule on either side.
#
# Nothing is read from the checkout's own repository: its configuration,
# hooks and index are what an agent working in the checkout can change, so
# a `core.fsmonitor` command, a `url.*.insteadOf` rewrite or a filter driver
# there would run outside the sandbox or steer the check. Every git command
# here runs against the new repository, with the caller's `GIT_*` variables
# cleared and the user's global and system git configuration ignored (an
# `include` there can name a file the agent can write), and the copy is
# written from the fetched blobs, not from the checkout's files, so nothing
# can change between the check and the copy.
#
# Any failure prints the reason and exits 1 without writing. On success a
# file is installed at <destination> with mode MODE (default 0755: the copies
# are scripts the user scope runs), and a directory's files are installed
# under <destination>, keeping their relative paths, with mode 0644; the
# directory is replaced as a whole, so files the source no longer has go,
# and so do local edits or files added there: callers that must keep a local
# edit (the setup skills do) check the destination before running this.
# `--check` runs the same checks, copies nothing and prints the SHA-256 of
# each file it would copy, as `<sha256>  <path>`.
#
# Exit codes: 0 copied (or verified), 1 refused, 2 usage error.

set -euo pipefail

usage() {
  echo "usage: verified-copy.sh [--mode MODE] [--upstream URL] [--branch NAME] <checkout> <path> <destination>" >&2
  echo "       verified-copy.sh --check [--upstream URL] [--branch NAME] <checkout> <path>" >&2
  exit 2
}

refuse() {
  echo "verified-copy: refused: $*" >&2
  exit 1
}

# The caller's environment must not reconfigure git (GIT_DIR, GIT_CONFIG_*,
# GIT_SSH_COMMAND, ...).
while IFS= read -r name; do
  unset "$name"
done < <(compgen -e | grep '^GIT_' || true)

check=0
mode=0755
upstream="https://github.com/apache/magpie.git"
branch="main"
while [ $# -gt 0 ]; do
  case "$1" in
    --check) check=1; shift ;;
    --mode) [ $# -ge 2 ] || usage; mode="$2"; shift 2 ;;
    --upstream) [ $# -ge 2 ] || usage; upstream="$2"; shift 2 ;;
    --branch) [ $# -ge 2 ] || usage; branch="$2"; shift 2 ;;
    --) shift; break ;;
    -*) usage ;;
    *) break ;;
  esac
done

if [ "$check" -eq 1 ]; then
  [ $# -eq 2 ] || usage
else
  [ $# -eq 3 ] || usage
fi
checkout="$1"
path="${2%/}"
dest="${3:-}"

case "$path" in
  "" | /* | .. | ../* | */../* | */.. | . | ./* | */./* | */.) refuse "'$2' is not a path inside the checkout" ;;
esac
case "$branch" in
  "" | -* | *[!A-Za-z0-9._/-]*) refuse "'$branch' is not a branch name" ;;
esac

[ -d "$checkout" ] || refuse "'$checkout' is not a directory"
root="$(cd "$checkout" && pwd -P)"

cache_root="$HOME/.cache/apache-magpie/framework"
if [ -d "$cache_root" ]; then
  cache_root="$(cd "$cache_root" && pwd -P)"
fi
case "$root/" in
  "$cache_root"/*) refuse "'$root' is the marketplace install's writable copy; copy from ~/.claude/magpie/security-tools/ instead" ;;
esac

[ -e "$root/.git" ] || refuse "'$root' is not the top level of a git checkout"
[ -e "$root/$path" ] || [ -L "$root/$path" ] || refuse "'$path' is not in '$root'"

work="$(mktemp -d "${TMPDIR:-/tmp}/verified-copy.XXXXXX")"
trap 'rm -rf "$work"' EXIT
repo="$work/upstream.git"

# Every git command runs on the new repository only, reading no global or
# system configuration (no `url.*.insteadOf`, `include` or template there);
# hooks are off for good measure (a bare fetch runs none).
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
git init --quiet --bare --template= "$repo"
g() {
  GIT_DIR="$repo" git --literal-pathspecs -c core.hooksPath=/dev/null "$@"
}

g fetch --quiet --no-tags -- "$upstream" "+refs/heads/$branch:refs/verified/fetched" ||
  refuse "could not fetch '$branch' from '$upstream'"
fetched="$(g rev-parse --verify --quiet "refs/verified/fetched^{commit}")" ||
  refuse "no fetched commit for '$branch' from '$upstream'"

# What upstream has under <path>: `<mode> <type> <blob>\t<name>`, NUL-separated.
names=()
blobs=()
while IFS= read -r -d '' entry; do
  meta="${entry%%$'\t'*}"
  name="${entry#*$'\t'}"
  read -r emode etype eblob <<<"$meta"
  case "$emode" in
    120000) refuse "'$name' is a symbolic link upstream" ;;
    160000) refuse "'$name' is a submodule upstream" ;;
  esac
  [ "$etype" = blob ] || refuse "'$name' is not a file upstream"
  case "$name" in
    "$path" | "$path"/*) ;;
    *) continue ;;
  esac
  names+=("$name")
  blobs+=("$eblob")
done < <(g ls-tree -r -z --full-tree "$fetched" -- "$path")
[ "${#names[@]}" -gt 0 ] || refuse "'$path' is not in '$branch' at $upstream ($fetched)"

# What the checkout has under <path>: regular files and directories only.
local_files=()
if [ -L "$root/$path" ]; then
  refuse "'$path' is a symbolic link"
elif [ -f "$root/$path" ]; then
  local_files+=("$path")
elif [ -d "$root/$path" ]; then
  while IFS= read -r -d '' found; do
    rel="${found#"$root"/}"
    if [ -L "$found" ]; then
      refuse "'$rel' is a symbolic link"
    elif [ -f "$found" ]; then
      local_files+=("$rel")
    elif [ ! -d "$found" ]; then
      refuse "'$rel' is not a regular file"
    fi
  done < <(find "$root/$path" -mindepth 1 -print0)
else
  refuse "'$path' is not a regular file or directory"
fi

# The same set of files, each with upstream's content.
problems="$(
  {
    for name in "${names[@]}"; do printf 'upstream\t%s\n' "$name"; done
    for name in ${local_files[@]+"${local_files[@]}"}; do printf 'checkout\t%s\n' "$name"; done
  } | sort -t$'\t' -k2 | awk -F'\t' '
    { seen[$2] = seen[$2] $1 }
    END {
      for (n in seen) {
        if (seen[n] == "upstream") print "missing in the checkout: " n
        else if (seen[n] == "checkout") print "not upstream (untracked or ignored): " n
      }
    }'
)"
for i in "${!names[@]}"; do
  name="${names[$i]}"
  [ -f "$root/$name" ] && [ ! -L "$root/$name" ] || continue
  have="$(g hash-object --no-filters -- "$root/$name")"
  if [ "$have" != "${blobs[$i]}" ]; then
    problems+="${problems:+$'\n'}modified: $name"
  fi
done
if [ -n "$problems" ]; then
  printf '%s\n' "$problems" | sort >&2
  refuse "'$path' differs from '$branch' at $upstream ($fetched); listed above"
fi

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

# Each file is written from its fetched blob.
blob_to() {
  g cat-file blob "$1" >"$2"
}

if [ "$check" -eq 1 ]; then
  for i in "${!names[@]}"; do
    blob_to "${blobs[$i]}" "$work/blob"
    printf '%s  %s\n' "$(sha256 "$work/blob")" "${names[$i]}"
  done
  exit 0
fi

if [ "${#names[@]}" -eq 1 ] && [ "${names[0]}" = "$path" ]; then
  mkdir -p "$(dirname "$dest")"
  blob_to "${blobs[0]}" "$work/blob"
  install -m "$mode" "$work/blob" "$dest"
  echo "verified-copy: installed $path at $dest (mode $mode, matches $fetched)"
  exit 0
fi

# A directory is built beside <destination> and then swapped in, so a file an
# earlier copy has but the source no longer has does not survive the refresh.
dest="${dest%/}"
parent="$(dirname "$dest")"
mkdir -p "$parent"
staging="$(mktemp -d "$parent/.verified-copy.XXXXXX")"
trap 'rm -rf "$work" "$staging"' EXIT
for i in "${!names[@]}"; do
  rel="${names[$i]#"$path"/}"
  mkdir -p "$(dirname "$staging/$rel")"
  blob_to "${blobs[$i]}" "$work/blob"
  install -m 0644 "$work/blob" "$staging/$rel"
done
chmod 0755 "$staging"
if [ -e "$dest" ] || [ -L "$dest" ]; then
  [ -d "$dest" ] && [ ! -L "$dest" ] || refuse "'$dest' exists and is not a directory"
  old="$staging.old"
  mv "$dest" "$old"
  mv "$staging" "$dest" || { mv "$old" "$dest"; refuse "could not move the new copy into '$dest'"; }
  rm -rf "$old"
else
  mv "$staging" "$dest"
fi
trap 'rm -rf "$work"' EXIT
echo "verified-copy: installed $path under $dest (matches $fetched)"
