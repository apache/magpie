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
// registers on OpenCode's `tool.execute.before` hook, inspects every `bash`
// command *before it runs*, and blocks the ones a framework guard denies by
// throwing — OpenCode aborts a tool call whose `tool.execute.before` handler
// throws, and surfaces the message to the model, mirroring a Claude deny.
//
// Each command goes through the launcher helper shared with Pi and Goose
// (tools/agent-isolation/pi/guard.ts): `PYTHONPATH=<framework>/tools/agent-guard/src
// magpie-python -m agent_guard --opencode`. A missing or failed launcher
// blocks; an error inside the engine fails open (docs/security/threat-model.md
// C-E5 and D4).
//
// Wiring: symlink this file from the framework checkout into `.opencode/plugin/`
// (project) or `~/.config/opencode/plugin/` (global). The helper is found from
// the file's real path, so a copy cannot load it and blocks every bash call.

import { realpathSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";

/** @type {import("@opencode-ai/plugin").Plugin} */
export const AgentGuardPlugin = async ({ worktree }) => {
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

  return {
    "tool.execute.before": async (input, output) => {
      if (input.tool !== "bash") return;
      const command = output?.args?.command;
      if (!command) return;

      if (helperError !== undefined) {
        throw new Error(
          `agent-guard: blocked, the OpenCode plugin could not load its guard helper (${helperError}); symlink tools/agent-guard/opencode/plugin.js from the framework checkout instead of copying it`,
        );
      }

      const reason = runGuard("opencode", command, worktree ?? process.cwd());
      if (reason) throw new Error(reason);
    },
  };
};
