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

// How the Pi extension, Goose hook, and OpenCode plugin run agent-guard,
// the same way the shell adapters do (plugins/magpie-agent-guard/hooks/hooks.json,
// .codex/config.toml, .github/hooks/magpie.json):
//
//   PYTHONPATH=<tools/agent-guard/src> magpie-python -m agent_guard --pi|--goose|--opencode
//
// with {"command", "cwd"} on stdin, and the same 30-second timeout. The launcher
// runs in cwd when that path is a directory, so its start-directory trust check
// uses the guarded command's directory rather than the hook process's own cwd.
// magpie-python runs Python 3.14 or exits 2; when the interpreter it picked
// cannot be executed, its exec fails with 126 or 127. A launcher or interpreter
// that cannot start, or a guard that does not finish in time, blocks the call
// instead of letting it through.

import { spawnSync } from "node:child_process";
import { statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const GUARD_SRC = fileURLToPath(new URL("../../agent-guard/src", import.meta.url));
const LAUNCHER = fileURLToPath(new URL("../../../plugins/magpie-setup/launcher/magpie-python", import.meta.url));

/** How long the guard may run, as the shell adapters' `"timeout": 30`. */
export const GUARD_TIMEOUT_MS = 30_000;

/** The deny reason when magpie-python is not installed, as the shell hooks print it. */
export const LAUNCHER_MISSING =
	"agent-guard: blocked, the Magpie launcher (~/.local/bin/magpie-python) is not installed. Run these in your own terminal, then retry:\n" +
	"    uv python install 3.14\n" +
	`    install -m 0755 ${LAUNCHER} ~/.local/bin/magpie-python`;

/** Whether path names an existing directory (following symlinks). */
function isDirectory(path: string): boolean {
	try {
		return statSync(path).isDirectory();
	} catch {
		return false;
	}
}

/** The guard's deny reason for a command, or null to allow it. */
export function runGuard(
	harness: "pi" | "goose" | "opencode",
	command: string,
	cwd: string,
	timeoutMs: number = GUARD_TIMEOUT_MS,
): string | null {
	const result = spawnSync(join(homedir(), ".local", "bin", "magpie-python"), ["-m", "agent_guard", `--${harness}`], {
		cwd: isDirectory(cwd) ? cwd : process.cwd(),
		input: JSON.stringify({ command, cwd }),
		encoding: "utf8",
		env: { ...process.env, PYTHONPATH: GUARD_SRC },
		timeout: timeoutMs,
	});
	if (result.error) {
		const code = (result.error as { code?: string }).code;
		if (code === "ENOENT") return LAUNCHER_MISSING;
		if (code === "ETIMEDOUT") {
			return `agent-guard: blocked, magpie-python did not finish within ${timeoutMs / 1000} s`;
		}
		// Any other spawn failure (permissions, ...) means the guard could not run.
		return `agent-guard: blocked, magpie-python could not run: ${result.error.message}`;
	}
	if (result.status === null) {
		// Killed by a signal: not an engine exit status, so it blocks.
		return `agent-guard: blocked, magpie-python was stopped by ${result.signal ?? "an unknown signal"}`;
	}
	if (result.status === 2) {
		return result.stdout.trim() || result.stderr.trim() || "agent-guard denied this command";
	}
	if (result.status === 126 || result.status === 127) {
		// The launcher's exec of the interpreter failed (not executable, or not
		// found), so agent_guard never ran: the same class of failure as #2545.
		const detail = result.stderr.trim();
		return (
			`agent-guard: blocked, magpie-python could not start its Python (exit ${result.status})` +
			(detail ? `: ${detail}` : "")
		);
	}
	// Exit 0 allows. Any other status is an error inside the engine itself, which
	// fails open by design (docs/security/threat-model.md C-E5 and D4), as a
	// non-blocking hook error does in the shell adapters; the launcher reports
	// its own failures with 2, and a failed exec with 126 or 127, handled above.
	return null;
}
