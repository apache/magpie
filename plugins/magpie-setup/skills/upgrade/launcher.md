<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Installing `magpie-python`

Read from [The launcher first](SKILL.md#the-launcher-first) when the launcher is missing, cannot start Python 3.14, or reports another version.
Every command here is for the user's own terminal.

`uv python install 3.14` comes first.
The launcher is installed from a copy the sandbox cannot have written, since every hook runs it outside the sandbox:

- **Marketplace**: from the plugin directory, `install -m 0755 "<this skill's directory>/../../launcher/magpie-python" ~/.local/bin/magpie-python`, resolved to an absolute path.
- **Pinned snapshot or framework checkout**, which sit in the sandbox-writable project: fetch it from `apache/magpie` at the lock's `ref` (a tag, or `main` for a checkout; never a commit id, which a fork can serve), compare it with the local copy, and install only if they match:

  ```bash
  t=$(mktemp) &&
    curl -fsSL "https://raw.githubusercontent.com/apache/magpie/<ref>/plugins/magpie-setup/launcher/magpie-python" -o "$t" &&
    cmp "$t" "<this skill's directory>/../../launcher/magpie-python" &&
    install -m 0755 "$t" ~/.local/bin/magpie-python
  ```

  A `cmp` difference means the local copy was changed, or the snapshot lags its `ref`: say so, and do not offer the install from the local copy.
