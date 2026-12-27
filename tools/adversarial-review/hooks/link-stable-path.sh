#!/bin/bash -p
# SPDX-License-Identifier: Apache-2.0
# https://www.apache.org/licenses/LICENSE-2.0
#
# Session-start hook for the magpie-adversarial-review plugin.
#
# Points the fixed path ~/.claude/magpie/adversarial-review at the tool inside the
# installed plugin version. The sandbox exclusion for `adversarial-review` names
# that fixed path, so it needs no wildcard where the plugin version sits. A `*`
# there also matches spaces: a command with extra `uv` options spliced in at that
# position (`--with <any package>`, a second `--from`) would run outside the
# sandbox once approved.
#
# Runs every session, so a marketplace upgrade moves the link without anyone
# re-pointing it. It only ever replaces a symlink; a real file or directory at
# the path is left alone and reported.
#
# The hook runs outside the sandbox, so the session environment does not choose
# what runs: the plugin starts it with a fixed bash in privileged mode, and its
# helpers come from the fixed system PATH below (the last entry is NixOS's
# system profile).
set -euo pipefail
PATH=/usr/bin:/bin:/usr/sbin:/sbin:/run/current-system/sw/bin
export PATH

# Drain any event JSON delivered on stdin (unused).
cat >/dev/null 2>&1 || true

root="${CLAUDE_PLUGIN_ROOT:-${PLUGIN_ROOT:-}}"
[ -n "$root" ] || exit 0
target="$root/tools/adversarial-review"
[ -d "$target" ] || exit 0

# shellcheck source=tools/plugin-links.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../plugin-links.sh"
version="$(plugin_version "$root")"
[ -n "$version" ] || version="unversioned"
# The launcher runs uv with UV_CACHE_DIR pointed here.
publish_uv_cache adversarial-review "$version"
link_dir="$HOME/.claude/magpie"
link="$link_dir/adversarial-review"

if [ -e "$link" ] && [ ! -L "$link" ]; then
  echo "magpie-adversarial-review: $link exists and is not a symlink; not replacing it" >&2
  exit 0
fi
if [ -L "$link" ] && [ "$(readlink "$link")" = "$target" ]; then
  exit 0
fi

mkdir -p "$link_dir"
advance_link "$target" "$link" "$version" "$root" ln -sfn
