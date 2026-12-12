<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Step U — a sandbox home for pnpm

Read from [`SKILL.md` → Step U](SKILL.md#step-u--host-only-uv-state) when a repository uses pnpm.

Where
  a repository uses pnpm (a tracked `pnpm-lock.yaml` or `pnpm-workspace.yaml`),
  propose adding to the project's own `.claude/settings.json`, with
  `<project>` the repository's name (lower-case letters, digits, `.`, `_`,
  `-`), spelled exactly as here: in `env`,
  `"PNPM_HOME": "~/.local/share/pnpm-sandbox/<project>"`,
  `"npm_config_cache_dir": "~/.local/share/pnpm-sandbox/<project>/cache"` and
  `"npm_config_cache": "~/.local/share/pnpm-sandbox/<project>/npm-cache"`
  (npm's own cache, for the commands pnpm hands to npm, which otherwise fail
  on `~/.npm` with a misleading `sudo chown` hint), spelled with a leading
  `~/` (pnpm expands nothing else); and
  `~/.local/share/pnpm-sandbox/<project>/` in `sandbox.filesystem.allowRead`
  and `allowWrite`. Also propose `mkdir -p ~/.local/share/pnpm-sandbox/<project>`
  for the user to run outside the sandbox: a grant takes effect only on a
  directory that exists, and a sandboxed command cannot create it, since
  `~/.local/share` is not writable. Without them a sandboxed `pnpm install` fails on
  `~/Library/pnpm`. Never put
  the home under `~/.cache/` or grant `~/.local/share/pnpm-sandbox/` itself:
  the project's hooks run the packages in it outside the sandbox, so only this
  project's sessions may write it. Never set `npm_config_store_dir`,
  `npm_config_state_dir` or `npm_config_virtual_store_dir`: pnpm keeps them
  in the home. Never turn on `npm_config_enable_global_virtual_store`: a
  virtual store outside the project hides the project's own `@types/*`
  packages from TypeScript. A dependency that ships `.idea/codeStyles`
  (`iconv-lite` 0.6.3) still fails a sandboxed install inside the project;
  point the user at the project-side override in
  [the troubleshooting entry](https://magpie.apache.org/docs/setup/sandbox-troubleshooting/#pnpm-install-fails-with-eperm-inside-the-sandbox).
  Never add the env where pnpm is not used:
  npm reads the same `npm_config_*` names and warns about each on every
  command.
