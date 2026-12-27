// Licensed to the Apache Software Foundation (ASF) under one
// or more contributor license agreements.  See the NOTICE file
// distributed with this work for additional information
// regarding copyright ownership.  The ASF licenses this file
// to you under the Apache License, Version 2.0 (the
// "License"); you may not use this file except in compliance
// with the License.  You may obtain a copy of the License at
//
//   http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing,
// software distributed under the License is distributed on an
// "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
// KIND, either express or implied.  See the License for the
// specific language governing permissions and limitations
// under the License.

// agent-guard for OpenCode.
//
// This is the OpenCode counterpart of the Claude Code `PreToolUse` hook: it
// inspects every shell command *before it runs*, and blocks the ones a
// framework guard denies by throwing — OpenCode aborts a tool call whose hook
// throws, and surfaces the message to the model, mirroring a Claude deny.
//
// It supports both OpenCode plugin APIs from one file:
// - V2 default export: `id` plus `setup(ctx)`, registering the hook with
//   `ctx.tool.hook("execute.before", ...)`. The V2 shell tool is `shell` (and
//   `bash` may appear before the input-repair alias resolves it).
// - V1 `server()` compatibility entrypoint, which returns the
//   `tool.execute.before` hook object for the `bash` tool. The named
//   `AgentGuardPlugin` export is kept for V1 releases that load named exports.
//
// Each command goes through the launcher helper shared with Pi and Goose
// (tools/agent-isolation/pi/guard.ts): `PYTHONPATH=<framework>/tools/agent-guard/src
// magpie-python -m agent_guard --opencode`. A missing or failed launcher
// blocks; an error inside the engine fails open (docs/security/threat-model.md
// C-E5 and D4).
//
// Wiring: symlink this file from the framework checkout into `.opencode/plugin/`
// (project) or `~/.config/opencode/plugin/` (global). The helper is found from
// the file's real path, so a copy cannot load it and blocks every bash or shell
// call.

import { realpathSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const PLUGIN_ID = "magpie.agent-guard";

/** Load the shared guard helper; the returned function throws on deny. */
async function loadGuard() {
  let runGuard;
  let helperError;
  try {
    const realPath = realpathSync(fileURLToPath(import.meta.url));
    const url = new URL(
      "../../agent-isolation/pi/guard.ts",
      pathToFileURL(realPath),
    );
    ({ runGuard } = await import(url.href));
  } catch (error) {
    helperError = error instanceof Error ? error.message || error.name : String(error);
  }

  return (command, cwd) => {
    if (helperError !== undefined) {
      throw new Error(
        `agent-guard: blocked, the OpenCode plugin could not load its guard helper (${helperError}); symlink tools/agent-guard/opencode/plugin.js from the framework checkout instead of copying it`,
      );
    }

    const reason = runGuard("opencode", command, cwd);
    if (reason) throw new Error(reason);
  };
}

/**
 * The command of a shell call, or null when there is none to check.
 * A command that is present but not a string blocks the call: the guard
 * never lets an input shape it cannot read run unchecked.
 */
function shellCommand(command) {
  if (command === undefined || command === null || command === "") return null;
  if (typeof command !== "string") {
    throw new Error(
      `agent-guard: blocked, the shell call's command is not a string (${typeof command})`,
    );
  }
  return command;
}

/** V1 plugin entrypoint: returns OpenCode V1 `tool.execute.before` hooks. */
export const AgentGuardPlugin = async ({ worktree } = {}) => {
  const guard = await loadGuard();

  return {
    "tool.execute.before": async (input, output) => {
      if (input?.tool !== "bash") return;
      const command = shellCommand(output?.args?.command);
      if (command === null) return;
      const base = worktree ?? process.cwd();
      const workdir = output.args.workdir;
      guard(command, typeof workdir === "string" && workdir ? resolve(base, workdir) : base);
    },
  };
};

/** V2 default definition; `server` keeps V1 1.18.29+ loading the same file. */
export default {
  id: PLUGIN_ID,
  async setup(ctx) {
    const guard = await loadGuard();

    await ctx.tool.hook("execute.before", async (event) => {
      if (event.tool !== "shell" && event.tool !== "bash") return;
      const input = event.input;
      const command = shellCommand(input && typeof input === "object" ? input.command : undefined);
      if (command === null) return;
      // A session OpenCode cannot find falls back to the plugin's location.
      const session = await ctx.session.get({ sessionID: event.sessionID });
      const base = session?.location?.directory ?? ctx.location?.directory ?? process.cwd();
      const workdir = input.workdir;
      const cwd = typeof workdir === "string" && workdir ? resolve(base, workdir) : base;
      guard(command, cwd);
    });
  },
  server: AgentGuardPlugin,
};
