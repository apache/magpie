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

// Run with `node --test tools/agent-isolation/pi/guard.test.ts`;
// tools/agent-isolation/tests/test_pi_policy.py wraps it.
//
// A stub magpie-python in a temporary HOME stands in for the launcher, so
// these tests need neither Python nor the real launcher.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { GUARD_TIMEOUT_MS, LAUNCHER_MISSING, runGuard } from "./guard.ts";

const ORIGINAL_HOME = process.env.HOME;
const GUARD_SRC = fileURLToPath(new URL("../../agent-guard/src", import.meta.url));
const LAUNCHER = fileURLToPath(new URL("../../../plugins/magpie-setup/launcher/magpie-python", import.meta.url));
const HOOK = fileURLToPath(new URL("../goose/hook.ts", import.meta.url));
const OPENCODE_PLUGIN = fileURLToPath(new URL("../../agent-guard/opencode/plugin.js", import.meta.url));
// Only the type-stripping flag (older Node needs it); not the test runner's own flags.
const NODE_ARGS = process.execArgv.filter((arg) => arg.includes("strip-types"));

const tempDirs: string[] = [];

/** A temporary directory, removed after the test. */
function tempDir(prefix: string): string {
	const dir = mkdtempSync(join(tmpdir(), prefix));
	tempDirs.push(dir);
	return dir;
}

afterEach(() => {
	process.env.HOME = ORIGINAL_HOME;
	for (const dir of tempDirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

/** A home whose installed magpie-python is a stub that records its call and runs `body`. */
function stub(body: string): { home: string; log: string } {
	const home = tempDir("magpie-guard-stub-");
	const dir = join(home, ".local", "bin");
	mkdirSync(dir, { recursive: true });
	const log = join(home, "call.log");
	writeFileSync(
		join(dir, "magpie-python"),
		`#!/bin/sh\nprintf '%s\\n' "$*" > '${log}'\nprintf '%s\\n' "$PYTHONPATH" >> '${log}'\npwd -P > '${log}.cwd'\n/bin/cat >> '${log}'\n${body}\n`,
	);
	chmodSync(join(dir, "magpie-python"), 0o755);
	return { home, log };
}

function withStub(body: string): string {
	const { home, log } = stub(body);
	process.env.HOME = home;
	return log;
}

test("a missing launcher denies with the install hint", () => {
	process.env.HOME = tempDir("magpie-guard-empty-");
	for (const harness of ["pi", "goose", "opencode"] as const) {
		const reason = runGuard(harness, "git status", "/tmp");
		assert.equal(reason, LAUNCHER_MISSING);
	}
	assert.match(LAUNCHER_MISSING, /magpie-python\) is not installed/);
	assert.match(LAUNCHER_MISSING, /uv python install 3\.14/);
	assert.ok(LAUNCHER_MISSING.includes(`install -m 0755 ${LAUNCHER} ~/.local/bin/magpie-python`));
});

test("a launcher found only on PATH is not started", () => {
	const { home, log } = stub("exit 0");
	const path = process.env.PATH;
	process.env.HOME = tempDir("magpie-guard-empty-");
	process.env.PATH = `${join(home, ".local", "bin")}:${path}`;
	try {
		assert.equal(runGuard("pi", "git status", "/tmp"), LAUNCHER_MISSING);
	} finally {
		process.env.PATH = path;
	}
	assert.equal(existsSync(log), false);
});

test("exit 2 denies with the reason on stdout", () => {
	withStub("echo 'agent-guard[no-verify]: no'; echo ignored >&2; exit 2");
	assert.equal(runGuard("pi", "git commit --no-verify", "/tmp"), "agent-guard[no-verify]: no");
});

test("exit 2 with only stderr denies with stderr (a launcher failure)", () => {
	withStub("echo 'magpie-python: no trusted Python 3.14; run uv python install 3.14' >&2; exit 2");
	assert.equal(runGuard("goose", "git status", "/tmp"), "magpie-python: no trusted Python 3.14; run uv python install 3.14");
});

test("exit 2 with no output denies with a default reason", () => {
	withStub("exit 2");
	assert.equal(runGuard("pi", "git status", "/tmp"), "agent-guard denied this command");
});

test("exit 0 allows", () => {
	withStub("exit 0");
	assert.equal(runGuard("pi", "git status", "/tmp"), null);
});

test("any other engine status allows (the engine's documented fail-open)", () => {
	withStub("echo 'Traceback ...' >&2; exit 1");
	assert.equal(runGuard("goose", "git status", "/tmp"), null);
});

test("a failed exec of the interpreter (126, 127) denies", () => {
	for (const status of [126, 127]) {
		withStub(`echo 'exec: python3.14: Permission denied' >&2; exit ${status}`);
		assert.equal(
			runGuard("pi", "git status", "/tmp"),
			`agent-guard: blocked, magpie-python could not start its Python (exit ${status}): exec: python3.14: Permission denied`,
		);
	}
	withStub("exit 126");
	assert.equal(runGuard("goose", "git status", "/tmp"), "agent-guard: blocked, magpie-python could not start its Python (exit 126)");
});

test("a guard that does not finish in time denies", () => {
	assert.equal(GUARD_TIMEOUT_MS, 30_000);
	withStub("exec /bin/sleep 10");
	const started = Date.now();
	assert.equal(runGuard("pi", "git status", "/tmp", 200), "agent-guard: blocked, magpie-python did not finish within 0.2 s");
	assert.ok(Date.now() - started < 5_000);
});

test("a launcher killed by a signal denies", () => {
	withStub("kill -9 $$");
	for (const harness of ["pi", "goose"] as const) {
		assert.equal(runGuard(harness, "git status", "/tmp"), "agent-guard: blocked, magpie-python was stopped by SIGKILL");
	}
});

test("the launcher gets -m agent_guard, the harness flag, PYTHONPATH and the command on stdin", () => {
	for (const harness of ["pi", "goose", "opencode"] as const) {
		const log = withStub("exit 0");
		runGuard(harness, "git status", "/work");
		const [args, pythonpath, stdin] = readFileSync(log, "utf8").split("\n");
		assert.equal(args, `-m agent_guard --${harness}`);
		assert.equal(pythonpath, GUARD_SRC);
		assert.deepEqual(JSON.parse(stdin), { command: "git status", cwd: "/work" });
	}
});

test("the launcher starts in the guard cwd when it is a directory", () => {
	const cwd = tempDir("magpie-guard-cwd-");
	const { home, log } = stub("exit 0");
	process.env.HOME = home;
	assert.equal(runGuard("opencode", "git status", cwd), null);
	assert.equal(realpathSync(readFileSync(`${log}.cwd`, "utf8").trim()), realpathSync(cwd));
});

test("the launcher falls back to the process cwd when the guard cwd is not a directory", () => {
	const dir = tempDir("magpie-guard-notdir-");
	const file = join(dir, "workdir.txt");
	writeFileSync(file, "");
	const fileLink = join(dir, "workdir-link");
	symlinkSync(file, fileLink);
	const dirLink = join(dir, "workdir-dir-link");
	symlinkSync(dir, dirLink);
	for (const cwd of [file, fileLink, join(dir, "missing")]) {
		const { home, log } = stub("exit 0");
		process.env.HOME = home;
		assert.equal(runGuard("opencode", "git status", cwd), null);
		assert.equal(realpathSync(readFileSync(`${log}.cwd`, "utf8").trim()), realpathSync(process.cwd()));
	}
	const { home, log } = stub("exit 0");
	process.env.HOME = home;
	assert.equal(runGuard("opencode", "git status", dirLink), null);
	assert.equal(realpathSync(readFileSync(`${log}.cwd`, "utf8").trim()), realpathSync(dir));
});

async function opencodeModule(url = pathToFileURL(OPENCODE_PLUGIN).href) {
	return import(url);
}

async function opencodePlugin(worktree?: string, url = pathToFileURL(OPENCODE_PLUGIN).href) {
	const { AgentGuardPlugin } = await opencodeModule(url);
	return AgentGuardPlugin({ worktree });
}

async function opencodeV2Plugin(
	directory = "/work",
	url = pathToFileURL(OPENCODE_PLUGIN).href,
	sessionDirectory: string | null = directory,
) {
	const { default: definition } = await opencodeModule(url);
	const sessionID = "ses_test";
	let hook: ((event: any) => Promise<void> | void) | undefined;
	await definition.setup({
		location: { directory },
		session: {
			get: async ({ sessionID: requested }: { sessionID: string }) => {
				assert.equal(requested, sessionID);
				// null: OpenCode does not know the session.
				return sessionDirectory === null ? undefined : { location: { directory: sessionDirectory } };
			},
		},
		tool: {
			hook: async (name: string, callback: (event: any) => Promise<void> | void) => {
				assert.equal(name, "execute.before");
				hook = callback;
				return { dispose: async () => {} };
			},
		},
	});
	assert.equal(typeof hook, "function");
	const registered = hook!;
	return async (event: any) => {
		await registered({ sessionID, ...event });
	};
}

test("the OpenCode plugin exports the V2 definition and the V1 compatibility entrypoint", async () => {
	const { default: definition, AgentGuardPlugin } = await opencodeModule();
	assert.equal(typeof definition.id, "string");
	assert.ok(definition.id.length > 0);
	assert.equal(typeof definition.setup, "function");
	assert.equal(typeof definition.server, "function");
	assert.equal(definition.server, AgentGuardPlugin);
});

test("the OpenCode plugin rejects a denied bash command with the guard reason", async () => {
	withStub("echo 'agent-guard[no-verify]: no'; exit 2");
	const plugin = await opencodePlugin("/work");
	await assert.rejects(
		plugin["tool.execute.before"](
			{ tool: "bash" },
			{ args: { command: "git commit --no-verify" } },
		),
		{ message: "agent-guard[no-verify]: no" },
	);
});

test("the OpenCode plugin rejects a bash command when the launcher is missing", async () => {
	process.env.HOME = tempDir("magpie-guard-empty-");
	const plugin = await opencodePlugin("/work");
	await assert.rejects(
		plugin["tool.execute.before"]({ tool: "bash" }, { args: { command: "git status" } }),
		{ message: LAUNCHER_MISSING },
	);
});

test("the OpenCode plugin allows a bash command when the guard exits 0", async () => {
	withStub("exit 0");
	const plugin = await opencodePlugin("/work");
	await plugin["tool.execute.before"]({ tool: "bash" }, { args: { command: "git status" } });
});

test("the OpenCode plugin does not start the launcher for non-bash tools or empty commands", async () => {
	const log = withStub("exit 0");
	const plugin = await opencodePlugin("/work");
	await plugin["tool.execute.before"]({ tool: "read" }, { args: { command: "git status" } });
	await plugin["tool.execute.before"]({ tool: "bash" }, { args: { command: "" } });
	assert.equal(existsSync(log), false);
});

test("the OpenCode plugin sends its worktree as cwd", async () => {
	const log = withStub("exit 0");
	const plugin = await opencodePlugin("/plugin-worktree");
	await plugin["tool.execute.before"]({ tool: "bash" }, { args: { command: "git status" } });
	const [args, , stdin] = readFileSync(log, "utf8").split("\n");
	assert.equal(args, "-m agent_guard --opencode");
	assert.deepEqual(JSON.parse(stdin), { command: "git status", cwd: "/plugin-worktree" });
});

test("the OpenCode plugin falls back to the process cwd without a worktree", async () => {
	const log = withStub("exit 0");
	const plugin = await opencodePlugin(undefined);
	await plugin["tool.execute.before"]({ tool: "bash" }, { args: { command: "git status" } });
	const [, , stdin] = readFileSync(log, "utf8").split("\n");
	assert.deepEqual(JSON.parse(stdin), { command: "git status", cwd: process.cwd() });
});

test("a copied OpenCode plugin fails closed for bash and allows non-bash tools", async () => {
	const project = tempDir("magpie-opencode-copy-");
	const pluginDir = join(project, ".opencode", "plugin");
	mkdirSync(pluginDir, { recursive: true });
	writeFileSync(join(project, "package.json"), '{"type":"module"}\n');
	const installedPlugin = join(pluginDir, "agent-guard.js");
	copyFileSync(OPENCODE_PLUGIN, installedPlugin);
	const { AgentGuardPlugin } = await import(`${pathToFileURL(installedPlugin).href}?copy-test`);
	const plugin = await AgentGuardPlugin({ worktree: project });
	await plugin["tool.execute.before"]({ tool: "read" }, { args: { command: "git status" } });
	await assert.rejects(
		plugin["tool.execute.before"]({ tool: "bash" }, { args: { command: "git status" } }),
		/could not load its guard helper/,
	);
});

test("the OpenCode plugin resolves guard.ts and the guard source through an install symlink", async () => {
	const project = tempDir("magpie-opencode-project-");
	const pluginDir = join(project, ".opencode", "plugin");
	mkdirSync(pluginDir, { recursive: true });
	const installedPlugin = join(pluginDir, "agent-guard.js");
	symlinkSync(OPENCODE_PLUGIN, installedPlugin);
	withStub("echo 'agent-guard[no-verify]: no'; exit 2");
	const { AgentGuardPlugin } = await import(`${pathToFileURL(installedPlugin).href}?symlink-test`);
	const plugin = await AgentGuardPlugin({ worktree: project });
	await assert.rejects(
		plugin["tool.execute.before"](
			{ tool: "bash" },
			{ args: { command: "git commit --no-verify" } },
		),
		{ message: "agent-guard[no-verify]: no" },
	);
});

test("the OpenCode V2 plugin rejects a denied shell command with the guard reason", async () => {
	withStub("echo 'agent-guard[no-verify]: no'; exit 2");
	const hook = await opencodeV2Plugin("/work");
	await assert.rejects(
		hook({ tool: "shell", input: { command: "git commit --no-verify" } }),
		{ message: "agent-guard[no-verify]: no" },
	);
});

test("the OpenCode V2 plugin also inspects the bash alias", async () => {
	const log = withStub("exit 0");
	const hook = await opencodeV2Plugin("/work");
	await hook({ tool: "bash", input: { command: "git status" } });
	const [args, , stdin] = readFileSync(log, "utf8").split("\n");
	assert.equal(args, "-m agent_guard --opencode");
	assert.deepEqual(JSON.parse(stdin), { command: "git status", cwd: "/work" });
});

test("the OpenCode V2 plugin rejects a shell command when the launcher is missing", async () => {
	process.env.HOME = tempDir("magpie-guard-empty-");
	const hook = await opencodeV2Plugin("/work");
	await assert.rejects(
		hook({ tool: "shell", input: { command: "git status" } }),
		{ message: LAUNCHER_MISSING },
	);
});

test("the OpenCode V2 plugin allows a shell command when the guard exits 0", async () => {
	withStub("exit 0");
	const hook = await opencodeV2Plugin("/work");
	await hook({ tool: "shell", input: { command: "git status" } });
});

test("the OpenCode V2 plugin does not start the launcher for non-shell tools or empty commands", async () => {
	const log = withStub("exit 0");
	const hook = await opencodeV2Plugin("/work");
	await hook({ tool: "read", input: { command: "git status" } });
	await hook({ tool: "shell", input: { command: "" } });
	assert.equal(existsSync(log), false);
});

test("the OpenCode V2 plugin sends the session directory or relative workdir as cwd", async () => {
	const log = withStub("exit 0");
	const hook = await opencodeV2Plugin(
		"/plugin-location",
		pathToFileURL(OPENCODE_PLUGIN).href,
		"/session-location",
	);
	await hook({ tool: "shell", input: { command: "git status" } });
	assert.deepEqual(JSON.parse(readFileSync(log, "utf8").split("\n")[2]), {
		command: "git status",
		cwd: "/session-location",
	});
	await hook({ tool: "shell", input: { command: "git status", workdir: "subdir" } });
	assert.deepEqual(JSON.parse(readFileSync(log, "utf8").split("\n")[2]), {
		command: "git status",
		cwd: "/session-location/subdir",
	});
});

test("the OpenCode V2 plugin starts the launcher in the session workdir", async () => {
	const sessionDirectory = tempDir("magpie-opencode-session-");
	const workdir = join(sessionDirectory, "subdir");
	mkdirSync(workdir);
	const { home, log } = stub("exit 0");
	process.env.HOME = home;
	const hook = await opencodeV2Plugin("/plugin-location", pathToFileURL(OPENCODE_PLUGIN).href, sessionDirectory);
	await hook({ tool: "shell", input: { command: "git status", workdir: "subdir" } });
	assert.equal(realpathSync(readFileSync(`${log}.cwd`, "utf8").trim()), realpathSync(workdir));
});

test("the OpenCode V2 plugin falls back to its location for a session OpenCode cannot find", async () => {
	const log = withStub("exit 0");
	const hook = await opencodeV2Plugin("/plugin-location", pathToFileURL(OPENCODE_PLUGIN).href, null);
	await hook({ tool: "shell", input: { command: "git status", workdir: "subdir" } });
	assert.deepEqual(JSON.parse(readFileSync(log, "utf8").split("\n")[2]), {
		command: "git status",
		cwd: "/plugin-location/subdir",
	});
});

test("the OpenCode plugin blocks a command that is not a string without starting the launcher", async () => {
	const log = withStub("exit 0");
	const plugin = await opencodePlugin("/work");
	const hook = await opencodeV2Plugin("/work");
	const blocked = /agent-guard: blocked, the shell call's command is not a string \(object\)/;
	await assert.rejects(
		plugin["tool.execute.before"]({ tool: "bash" }, { args: { command: ["git", "status"] } }),
		blocked,
	);
	await assert.rejects(hook({ tool: "shell", input: { command: ["git", "status"] } }), blocked);
	assert.equal(existsSync(log), false);
});

test("a copied OpenCode V2 plugin fails closed for shell and allows non-shell tools", async () => {
	const project = tempDir("magpie-opencode-copy-v2-");
	const pluginDir = join(project, ".opencode", "plugin");
	mkdirSync(pluginDir, { recursive: true });
	writeFileSync(join(project, "package.json"), '{"type":"module"}\n');
	const installedPlugin = join(pluginDir, "agent-guard.js");
	copyFileSync(OPENCODE_PLUGIN, installedPlugin);
	const hook = await opencodeV2Plugin(project, `${pathToFileURL(installedPlugin).href}?copy-v2-test`);
	await hook({ tool: "read", input: { command: "git status" } });
	await assert.rejects(
		hook({ tool: "shell", input: { command: "git status" } }),
		/could not load its guard helper/,
	);
});

test("the OpenCode V2 plugin resolves guard.ts and the guard source through an install symlink", async () => {
	const project = tempDir("magpie-opencode-symlink-v2-");
	const pluginDir = join(project, ".opencode", "plugin");
	mkdirSync(pluginDir, { recursive: true });
	const installedPlugin = join(pluginDir, "agent-guard.js");
	symlinkSync(OPENCODE_PLUGIN, installedPlugin);
	withStub("echo 'agent-guard[no-verify]: no'; exit 2");
	const hook = await opencodeV2Plugin(project, `${pathToFileURL(installedPlugin).href}?symlink-v2-test`);
	await assert.rejects(
		hook({ tool: "shell", input: { command: "git commit --no-verify" } }),
		{ message: "agent-guard[no-verify]: no" },
	);
});

test("the Goose hook blocks a shell call the guard denies", () => {
	const { home } = stub("echo 'agent-guard[no-verify]: no'; exit 2");
	const result = spawnSync(process.execPath, [...NODE_ARGS, HOOK], {
		input: JSON.stringify({ tool_name: "shell", tool_input: { command: "git commit --no-verify" }, working_dir: tmpdir() }),
		encoding: "utf8",
		env: { ...process.env, HOME: home },
	});
	assert.equal(result.status, 0, result.stderr);
	assert.deepEqual(JSON.parse(result.stdout), { decision: "block", reason: "agent-guard[no-verify]: no" });
});

test("the Goose hook blocks a shell call when the launcher is missing", () => {
	const empty = tempDir("magpie-guard-empty-");
	const result = spawnSync(process.execPath, [...NODE_ARGS, HOOK], {
		input: JSON.stringify({ tool_name: "shell", tool_input: { command: "git status" }, working_dir: tmpdir() }),
		encoding: "utf8",
		env: { ...process.env, HOME: empty },
	});
	assert.equal(result.status, 0, result.stderr);
	assert.deepEqual(JSON.parse(result.stdout), { decision: "block", reason: LAUNCHER_MISSING });
});

// The Pi extension imports Pi itself, so it cannot run here; check its source
// instead, so a regression to a bare python3 (#2545) or a dropped guard fails.
const ADAPTERS = fileURLToPath(new URL("..", import.meta.url));

test("the Pi extension and the Goose hook run the guard through runGuard with their own flag", () => {
	const pi = readFileSync(join(ADAPTERS, "pi", "magpie.ts"), "utf8");
	const goose = readFileSync(join(ADAPTERS, "goose", "hook.ts"), "utf8");
	assert.match(pi, /^function guard\(command: string, cwd: string\): string \| null \{\n\treturn runGuard\("pi", command, cwd\);\n\}$/m);
	assert.match(pi, /const denied = guard\(command, ctx\.cwd\);/);
	assert.match(goose, /^function guard\(command: string, cwd: string\): string \| null \{\n\treturn runGuard\("goose", command, cwd\);\n\}$/m);
	assert.match(goose, /const denied = guard\(command, cwd\);/);
});

test("no adapter starts Python other than through magpie-python", () => {
	const sources = readdirSync(ADAPTERS, { recursive: true, encoding: "utf8" }).filter(
		(file) => /\.(ts|js)$/.test(file) && !file.endsWith(".test.ts") && !file.includes("node_modules"),
	);
	assert.ok(sources.includes(join("pi", "magpie.ts")) && sources.includes(join("goose", "hook.ts")));
	assert.ok(existsSync(OPENCODE_PLUGIN), `missing OpenCode adapter: ${OPENCODE_PLUGIN}`);
	const files = [...sources.map((file) => join(ADAPTERS, file)), OPENCODE_PLUGIN];
	for (const file of files) {
		const text = readFileSync(file, "utf8");
		assert.doesNotMatch(text, /\bspawn(?:Sync)?\(\s*["'`]python[\d.]*["'`]/, file);
		assert.doesNotMatch(text, /__init__\.py|agent-guard\.py/, file);
	}
});
