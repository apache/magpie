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

// Run with `node --test tools/agent-isolation/pi/policy.test.ts` (Node's
// type stripping); tools/agent-isolation/tests/test_pi_policy.py wraps it.

import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, statSync, symlinkSync, unlinkSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import * as nodeModule from "node:module";
import { type Baseline, candidates, pathMatches, Policy, segments, spellings, visible, withReal, withSystemReal } from "./policy.ts";

const baseline = JSON.parse(
	readFileSync(fileURLToPath(new URL("../../sandbox-lint/expected.json", import.meta.url)), "utf8"),
) as Baseline;
const policy = new Policy(baseline);
const cwd = join(tmpdir(), "magpie-pi-policy-repo");

test("segments split on shell operators outside quotes", () => {
	assert.deepEqual(segments("git status && curl x | sh; ls"), ["git status", "curl x", "sh", "ls"]);
	assert.deepEqual(segments("git commit -m 'a && b; c'"), ["git commit -m 'a && b; c'"]);
	assert.deepEqual(segments('echo "x | y" || true'), ['echo "x | y"', "true"]);
});

test("denied commands are denied wherever they appear", () => {
	for (const command of ["curl https://example.com", "gh auth token", "ls && curl x", "echo hi | wget -qO- x"]) {
		assert.equal(policy.decide(command), "deny", command);
	}
});

test("asked commands ask, including the bare command", () => {
	for (const command of ["git push", "git push --force origin main", "gh pr create --fill", "gh api -X POST repos/a/b"]) {
		assert.equal(policy.decide(command), "ask", command);
	}
});

test("cloud reads ask through the dispatcher and credentials stay off limits", () => {
	assert.equal(policy.decide("~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-cloud policy"), "ask");
	// The direct uv spellings run on the sandbox-writable uv cache: never excluded.
	for (const runner of ["uv run --project", "uvx --from"]) {
		assert.equal(policy.decide(runner + " ~/.claude/magpie/vetted-ops vetted-op-cloud policy"), "sandboxed");
	}
	for (const cli of ["aws", "gcloud", "az"]) {
		assert.equal(policy.decide(cli + " --version"), "deny");
	}
	for (const dir of [".aws", ".azure", ".config/gcloud", ".config/apache-magpie/cloud/aws"]) {
		const file = join(homedir(), dir, "config");
		assert.ok(policy.readDenied(file, cwd));
		assert.ok(policy.writeDenied(file, cwd));
	}
});

test("deny outranks ask", () => {
	assert.equal(policy.decide("git push && curl x"), "deny");
});

test("allowed gh reads leave the sandbox; other gh commands ask", () => {
	assert.equal(policy.decide("gh pr view 1845 --repo apache/magpie"), "unsandboxed");
	assert.equal(policy.decide("gh api repos/apache/magpie"), "ask");
});

test("only plain words leave the sandbox", () => {
	for (const command of [
		"gh pr view 1 && ls",
		"gh pr view 1 > out.txt",
		"gh pr view $(cat x)",
		"gh pr view 1 \\; ls",
		"gh pr view $'1'",
		'gh pr view "1"',
		"gh pr view 1 &",
		"gh pr view `id`",
	]) {
		assert.equal(policy.decide(command), "sandboxed", command);
	}
});

test("everything else runs sandboxed", () => {
	for (const command of ["git status", "uv run pytest", "python3 -c 'print(1)'", "rm -rf build"]) {
		assert.equal(policy.decide(command), "sandboxed", command);
	}
});

test("native reads of credential paths and .env files are refused", () => {
	assert.ok(policy.readDenied("~/.ssh/id_ed25519", cwd));
	assert.ok(policy.readDenied(join(homedir(), ".aws", "credentials"), cwd));
	assert.ok(policy.readDenied(".env", cwd));
	assert.ok(policy.readDenied("sub/dir/.env.local", cwd));
	assert.equal(policy.readDenied("README.md", cwd), null);
	assert.equal(policy.readDenied("~/.gitconfig", cwd), null);
});

test("native writes of agent and Pi configuration are refused", () => {
	assert.ok(policy.writeDenied(".claude/settings.json", cwd));
	assert.ok(policy.writeDenied(".pi/settings.json", cwd));
	assert.ok(policy.writeDenied("~/.pi/agent/settings.json", cwd));
	assert.ok(policy.writeDenied("~/.ssh/config", cwd));
	assert.equal(policy.writeDenied("src/app.py", cwd), null);
});

test("Pi's stored provider credentials are not readable, and the rest of its directory is", () => {
	assert.ok(policy.readDenied("~/.pi/agent/auth.json", cwd));
	assert.ok(policy.readDenied(join(homedir(), ".pi", "agent", "auth.json"), cwd));
	for (const root of ["~/.pi", "~/.pi/agent", "~/.pi/agent/auth.json"]) assert.ok(policy.treeDenied(root, cwd), root);
	assert.ok(policy.sandboxConfig(cwd).filesystem.denyRead.includes(join(homedir(), ".pi", "agent", "auth.json")));
	assert.equal(policy.readDenied("~/.pi/agent/settings.json", cwd), null);
	assert.equal(policy.readDenied("~/.pi/agent/git/github.com/apache/magpie/README.md", cwd), null);
	assert.equal(policy.treeDenied("~/.pi/agent/git", cwd), null);
});

/** A directory with the entries git recognises a git directory by. */
function gitDirectory(path: string): string {
	for (const dir of ["objects", "refs", "hooks"]) mkdirSync(join(path, dir), { recursive: true });
	writeFileSync(join(path, "HEAD"), "ref: refs/heads/main\n");
	return path;
}

test("native writes in a git directory are refused, the personal layer excepted", () => {
	const ws = mkdtempSync(join(tmpdir(), "magpie-pi-git-"));
	gitDirectory(join(ws, ".git"));
	symlinkSync(join(ws, ".git"), join(ws, "link"));
	for (const path of [
		".git",
		".git/config",
		".git/config.worktree",
		".git/hooks/pre-commit",
		".git/info/attributes",
		".git/modules/lib/config",
		".git/worktrees/w/config.worktree",
		".git/apache-magpie/../config",
		".git/apache-magpie/nested/.git/config",
		"vendor/lib/.git",
		"vendor/lib/.git/hooks/post-checkout",
		"link/config",
	]) {
		assert.match(policy.writeDenied(path, ws) ?? "", /git directory/, path);
	}
	for (const path of [".git/apache-magpie/user.md", ".git/info/exclude", ".gitignore", ".github/workflows/ci.yml", "src/git/config"]) {
		assert.equal(policy.writeDenied(path, ws), null, path);
	}
	assert.ok(policy.writeDenied(".git/apache-magpie/tools/vetted-ops/config.toml", ws));
	assert.equal(policy.readDenied(".git/config", ws), null);
});

test("a git directory kept elsewhere is recognised by its content", () => {
	const root = mkdtempSync(join(tmpdir(), "magpie-pi-gitdir-"));
	const store = gitDirectory(join(root, "store"));
	const sub = gitDirectory(join(store, "modules", "lib"));
	const admin = join(store, "worktrees", "ws");
	const ws = join(root, "ws");
	mkdirSync(admin, { recursive: true });
	mkdirSync(ws);
	writeFileSync(join(admin, "HEAD"), "ref: refs/heads/topic\n");
	writeFileSync(join(admin, "commondir"), "../..\n");
	writeFileSync(join(ws, ".git"), `gitdir: ${admin}\n`);
	for (const path of [
		join(ws, ".git"),
		join(admin, "config.worktree"),
		join(store, "config"),
		join(store, "hooks", "pre-commit"),
		join(sub, "config"),
		join(sub, "hooks", "new", "file"),
	]) {
		assert.match(policy.writeDenied(path, ws) ?? "", /git directory/, path);
	}
	assert.equal(policy.writeDenied(join(store, "apache-magpie", "user.md"), ws), null);
	assert.equal(policy.writeDenied(join(sub, "apache-magpie", "user.md"), ws), null);
	assert.equal(policy.writeDenied(join(root, "notes.md"), ws), null);
	// A linked worktree kept inside the bare repository is an ordinary working folder.
	const inside = join(store, "main");
	mkdirSync(inside);
	writeFileSync(join(inside, ".git"), `gitdir: ${admin}\n`);
	assert.equal(policy.writeDenied("src/app.py", inside), null);
	assert.match(policy.writeDenied(".git", inside) ?? "", /git directory/);
	assert.match(policy.writeDenied("config", store) ?? "", /git directory/);
});

const onMacOS = { skip: process.platform !== "darwin" };

test("macOS's other spellings of a path are checked as the usual one", onMacOS, () => {
	const root = realpathSync.native(mkdtempSync(join(tmpdir(), "magpie-pi-alias-")));
	mkdirSync(join(root, "secret"));
	writeFileSync(join(root, "secret", "key"), "x");
	writeFileSync(join(root, "open.txt"), "x");
	const rules = new Policy({ permissions: { deny: [`Read(${root}/secret/**)`, "Edit(settings.json)"] } });
	assert.ok(existsSync(`/System/Volumes/Data${root}`));
	for (const prefix of ["/System/Volumes/Data", "/system/volumes/data", "/.nofollow", "/.nofollow/System/Volumes/Data"]) {
		if (!existsSync(prefix + root)) continue; // `/.nofollow` depends on the macOS release
		assert.ok(rules.readDenied(`${prefix}${root}/secret/key`, root), prefix);
		assert.ok(rules.writeDenied(`${prefix}${root}/secret/new`, root), prefix);
		assert.ok(rules.writeDenied(`${prefix}${root}/settings.json`, root), prefix);
		assert.ok(rules.treeDenied(`${prefix}${root}`, root), prefix);
		assert.equal(rules.readDenied(`${prefix}${root}/open.txt`, root), null, prefix);
		assert.equal(candidates(`${prefix}${root}/open.txt`, root).at(-1), join(root, "open.txt"));
	}
	for (const above of ["/System", "/System/Volumes", "/System/Volumes/Data"]) assert.ok(rules.treeDenied(above, root), above);
});

test("a path that exists but cannot be resolved is refused", onMacOS, () => {
	const root = mkdtempSync(join(tmpdir(), "magpie-pi-inode-"));
	writeFileSync(join(root, "file"), "x");
	const file = statSync(join(root, "file"));
	const dir = statSync(root);
	const byInode = `/.vol/${file.dev}/${file.ino}`;
	assert.ok(existsSync(byInode));
	assert.ok(policy.readDenied(byInode, root));
	assert.ok(policy.writeDenied(byInode, root));
	assert.ok(policy.treeDenied(`/.vol/${dir.dev}/${dir.ino}`, root));
	assert.ok(policy.writeDenied(`/.vol/${dir.dev}/${dir.ino}/new`, root));
});

test("letter case and Unicode form do not matter where the filesystem ignores them", onMacOS, () => {
	assert.ok(policy.writeDenied(".PI/settings.json", cwd));
	assert.ok(policy.writeDenied(".claude/Settings.json", cwd));
	assert.ok(policy.writeDenied("sub/.GIT/config", cwd));
	assert.ok(pathMatches("//**/.env", "/x/.ENV", cwd));
	assert.ok(pathMatches("/x/caf\u00e9/**", "/x/cafe\u0301/key", cwd));
});

test("a symlink cannot reach a denied path", () => {
	const root = mkdtempSync(join(tmpdir(), "magpie-pi-link-"));
	mkdirSync(join(root, "secret"));
	writeFileSync(join(root, "secret", "key"), "x");
	mkdirSync(join(root, "ws"));
	symlinkSync(join(root, "secret"), join(root, "ws", "link"));
	const linked = new Policy({ permissions: { deny: [`Read(${root}/secret/**)`] } });
	const ws = join(root, "ws");
	assert.ok(linked.readDenied("link/key", ws));
	assert.ok(linked.writeDenied("link/new-file", ws));
	assert.equal(linked.readDenied("other", ws), null);
});

test("writes outside the working folder are flagged, links included", () => {
	const root = mkdtempSync(join(tmpdir(), "magpie-pi-ws-"));
	const ws = join(root, "ws");
	mkdirSync(ws);
	mkdirSync(join(root, "elsewhere"));
	symlinkSync(join(root, "elsewhere"), join(ws, "out"));
	assert.equal(policy.outsideWorkspace("src/new.py", ws), false);
	assert.equal(policy.outsideWorkspace(join(ws, "a.txt"), ws), false);
	assert.equal(policy.outsideWorkspace("../elsewhere/x", ws), true);
	assert.equal(policy.outsideWorkspace(join(root, "elsewhere", "x"), ws), true);
	assert.equal(policy.outsideWorkspace("out/x", ws), true);
	assert.equal(policy.outsideWorkspace("/tmp/x", ws), true);
	assert.equal(policy.outsideWorkspace("~/notes.txt", ws), true);
});

test("a dangling link is followed to where a write through it would land", () => {
	const root = mkdtempSync(join(tmpdir(), "magpie-pi-dangling-"));
	const ws = join(root, "ws");
	mkdirSync(ws);
	mkdirSync(join(root, "outside"));
	// The target file does not exist yet, so the link dangles.
	symlinkSync(join(root, "outside", "new.txt"), join(ws, "dangling"));
	assert.equal(policy.outsideWorkspace("dangling", ws), true);
	assert.ok(candidates("dangling", ws).some((p) => p.endsWith(join("outside", "new.txt"))));
	const guarded = new Policy({ permissions: { deny: [`Read(${root}/outside/**)`] } });
	assert.ok(guarded.writeDenied("dangling", ws));
});

test("a link planted in an allowed directory does not widen the sandbox grant", () => {
	const root = mkdtempSync(join(tmpdir(), "magpie-pi-grant-"));
	mkdirSync(join(root, "wide"));
	symlinkSync(join(root, "wide"), join(root, "cache"));
	const allowed = withSystemReal([join(root, "cache")]);
	assert.ok(!allowed.some((p) => p.endsWith("/wide")), allowed.join(", "));
	// macOS's fixed /tmp link is still added, so a /tmp entry matches /private/tmp.
	if (existsSync("/private/tmp")) assert.deepEqual(withSystemReal(["/tmp/x"]), ["/tmp/x", "/private/tmp/x"]);
	// Deny lists still resolve fully: widening a denial is safe.
	assert.ok(withReal([join(root, "cache")]).some((p) => p.endsWith("/wide")));
});

const NBSP = "\u00a0";

/** A working folder `ws` with links to a folder `outside` that holds `secret.txt` and `notes.txt`. */
function linkedWorkspace(ws = "ws"): { ws: string; outside: string; rules: Policy } {
	const root = realpathSync.native(mkdtempSync(join(tmpdir(), "magpie-pi-spelling-")));
	const outside = join(root, "outside");
	mkdirSync(join(root, ws));
	mkdirSync(outside);
	for (const name of ["secret.txt", "notes.txt"]) writeFileSync(join(outside, name), "x");
	for (const link of ["a b", "it\u2019s", "at 5\u202fPM.d"]) symlinkSync(outside, join(root, ws, link));
	return { ws: join(root, ws), outside, rules: new Policy({ permissions: { deny: [`Read(${outside}/secret.txt)`] } }) };
}

const SPELLED = [`a${NBSP}b`, "a\u3000b", "it's", "at 5 PM.d"];

test("spellings lists what Pi may open and keeps the fixed part", () => {
	assert.deepEqual(spellings("/w/plain.txt"), ["/w/plain.txt"]);
	assert.ok(spellings(`/w/a${NBSP}b`).includes("/w/a b"));
	assert.ok(spellings("/w/it's").includes("/w/it\u2019s"));
	assert.ok(spellings("/w/at 5 PM.png").includes("/w/at 5\u202fPM.png"));
	assert.ok(spellings("/w/\u00e9").includes("/w/e\u0301"));
	assert.ok(spellings(`/w/it's${NBSP}\u00e9`).includes("/w/it\u2019s e\u0301"));
	assert.deepEqual(spellings("/it's/x", "/it's"), ["/it's/x"]);
});

test("the rules cover every spelling of a path that Pi may open", () => {
	const { ws, rules } = linkedWorkspace();
	for (const name of SPELLED) {
		const target = join(ws, name, "secret.txt");
		for (const access of ["read", "tree", "write"] as const) {
			assert.match(rules.fileRefusal(access, target, target, ws) ?? "", /is denied|would read/, `${access} ${name}`);
		}
	}
});

test("a missing name with an existing similar one is refused and both are shown", () => {
	const { ws, rules } = linkedWorkspace();
	const target = join(ws, `a${NBSP}b`, "notes.txt");
	const reason = rules.fileRefusal("read", target, target, ws) ?? "";
	assert.ok(reason.includes("a\\u00a0b") && reason.includes(join(ws, "a b", "notes.txt")), reason);
	// The exact name passes, and so does a name nothing resembles.
	for (const name of ["a b/notes.txt", "it\u2019s/notes.txt", `new${NBSP}file.txt`, "it's new.txt"]) {
		assert.equal(rules.fileRefusal("write", join(ws, name), join(ws, name), ws), null, name);
	}
});

test("a name is refused when its plain-space form exists as well", () => {
	const { ws, rules } = linkedWorkspace();
	writeFileSync(join(ws, `c${NBSP}d`), "x");
	assert.equal(rules.fileRefusal("read", `c${NBSP}d`, join(ws, `c${NBSP}d`), ws), null);
	writeFileSync(join(ws, "c d"), "x");
	assert.match(rules.fileRefusal("read", `c${NBSP}d`, join(ws, `c${NBSP}d`), ws) ?? "", /ambiguous/);
});

test("a new file below a similar name of an outside link counts as outside", () => {
	const { ws, outside, rules } = linkedWorkspace();
	for (const name of SPELLED) {
		const target = join(ws, name, "new.txt");
		assert.equal(rules.outsideTarget(target, target, ws), join(outside, "new.txt"), name);
	}
	assert.equal(rules.outsideTarget("new.txt", join(ws, "new.txt"), ws), null);
	assert.equal(rules.outsideTarget("it's new.txt", join(ws, "it's new.txt"), ws), null);
});

test("a quote or an accent in the working folder's own name does not make writes outside ones", () => {
	const { ws, rules } = linkedWorkspace("Zo\u00e9's code");
	assert.equal(rules.outsideTarget("new.txt", join(ws, "new.txt"), ws), null);
	assert.equal(rules.fileRefusal("write", "new.txt", join(ws, "new.txt"), ws), null);
});

test("a write whose spellings lead to different places outside is refused", () => {
	const { ws, outside, rules } = linkedWorkspace();
	const root = join(ws, "..");
	for (const link of ["c d", "it\u2019s", "at 5\u202fPM.d"]) symlinkSync(outside, join(root, link));
	for (const name of [`c${NBSP}d`, "c\u3000d", "it's", "at 5 PM.d"]) {
		const target = join(root, name, "new.txt");
		const reason = rules.fileRefusal("write", target, target, ws) ?? "";
		assert.ok(reason.includes("ambiguous") && reason.includes(join(outside, "new.txt")), `${name}: ${reason}`);
	}
	// A path that merely has other spellings is one place.
	mkdirSync(join(root, "d\u00e9j\u00e0"));
	for (const name of ["it's new.txt", `x${NBSP}y.txt`, "\u00e9t\u00e9.txt", "d\u00e9j\u00e0/\u00e9t\u00e9.txt", "at 7 PM.txt"]) {
		const target = candidates(join(root, name), ws).at(-1) ?? "";
		assert.equal(rules.fileRefusal("write", target, target, ws), null, name);
		assert.equal(rules.outsideTarget(target, target, ws), target, name);
	}
});

test("two existing folders whose names look alike are two places", () => {
	const { ws, outside, rules } = linkedWorkspace();
	const root = join(ws, "..");
	const refused = (target: string, other: string) => {
		const reason = rules.fileRefusal("write", target, target, ws) ?? "";
		assert.ok(reason.includes(`goes to ${visible(target)} or to ${visible(other)}`), `${visible(target)}: ${reason}`);
	};
	// Both outside the working folder, for a file directly in them or further down.
	for (const name of [`d${NBSP}x`, "d x"]) mkdirSync(join(root, name));
	for (const file of ["new.txt", join("sub", "new.txt")]) refused(join(root, `d${NBSP}x`, file), join(root, "d x", file));
	// One inside, and a link that leads out of it: the file inside may be the one meant.
	mkdirSync(join(ws, `a${NBSP}b`));
	writeFileSync(join(ws, `a${NBSP}b`, "old.txt"), "x");
	for (const file of ["old.txt", "new.txt", join("sub", "new.txt")]) refused(join(ws, `a${NBSP}b`, file), join(outside, file));
	// Both inside: nothing to approve.
	for (const name of [`e${NBSP}f`, "e f"]) mkdirSync(join(ws, name));
	const inside = join(ws, `e${NBSP}f`, "new.txt");
	assert.equal(rules.fileRefusal("write", inside, inside, ws), null);
	assert.equal(rules.outsideTarget(inside, inside, ws), null);
	// The plain name leads to one place only.
	const plain = join(root, "d x", "new.txt");
	assert.equal(rules.fileRefusal("write", plain, plain, ws), null);
});

test("characters that hide or reorder text are shown as escapes", () => {
	for (const ch of ["\u00a0", "\u00ad", "\u061c", "\u200b", "\u202e", "\u2060", "\u2066", "\u2069", "\ufeff"]) {
		assert.equal(visible(`a${ch}b`), `a\\u${ch.charCodeAt(0).toString(16).padStart(4, "0")}b`);
	}
	assert.equal(visible("/w/it's \u00e9.txt"), "/w/it's \u00e9.txt");
});

type ToolCall = (event: object, ctx: object) => Promise<{ block?: boolean; reason?: string } | undefined>;

/** The extension's `tool_call` handler, or null when this Node cannot replace the Pi package it imports. */
async function toolCallHandler(t: { after(fn: () => void): void }): Promise<ToolCall | null> {
	// Node 22.15+; the Pi package is not installed here, so its one import is replaced.
	const { registerHooks } = nodeModule as { registerHooks?: (hooks: object) => { deregister(): void } };
	if (!registerHooks) return null;
	const stub = "data:text/javascript,export const createBashTool = () => ({});";
	const hooks = registerHooks({
		resolve: (name: string, context: object, next: (n: string, c: object) => object) =>
			name === "@earendil-works/pi-coding-agent" ? { url: stub, shortCircuit: true } : next(name, context),
	});
	t.after(() => hooks.deregister());
	const extension = (await import(new URL("./magpie.ts", import.meta.url).href)).default;
	const handlers: Record<string, ToolCall> = {};
	extension({
		registerFlag() {},
		registerTool() {},
		on: (name: string, handler: ToolCall) => (handlers[name] = handler),
	});
	return handlers.tool_call;
}

test("an approved write goes to the place the user was shown", async (t) => {
	const handler = await toolCallHandler(t);
	if (!handler) return t.skip("node has no module.registerHooks");
	const { ws, outside } = linkedWorkspace();
	const root = join(ws, "..");
	const asked: string[] = [];
	let whileAsking = () => {};
	const ctx = { cwd: ws, hasUI: true, ui: { confirm: async (_title: string, text: string) => (asked.push(text), whileAsking(), true) } };
	const write = async (path: string) => {
		const input = { path };
		return { result: await handler({ toolName: "write", input }, ctx), path: input.path };
	};

	// Pi gets the approved path, not the one the agent named.
	assert.deepEqual(await write(`a${NBSP}b/new.txt`), { result: undefined, path: join(outside, "new.txt") });
	// Unusual characters are shown as escapes.
	assert.equal((await write(join(root, `x${NBSP}y.txt`))).result, undefined);
	assert.deepEqual(asked.splice(0), [`write ${join(outside, "new.txt")}`, `write ${join(root, "x\\u00a0y.txt")}`]);
	// Two possible places: refused without asking.
	symlinkSync(outside, join(root, "c d"));
	assert.match((await write(join(root, `c${NBSP}d`, "new.txt"))).result?.reason ?? "", /ambiguous/);
	assert.deepEqual(asked, []);
	// A link that appears while the prompt is open does not inherit the approval.
	whileAsking = () => symlinkSync(outside, join(root, "e f"));
	assert.match((await write(join(root, `e${NBSP}f`, "new.txt"))).result?.reason ?? "", /changed while waiting/);
	// Nor does one that is re-pointed, below the working folder.
	mkdirSync(join(root, "elsewhere"));
	whileAsking = () => {
		unlinkSync(join(ws, "a b"));
		symlinkSync(join(root, "elsewhere"), join(ws, "a b"));
	};
	assert.match((await write(`a${NBSP}b/new.txt`)).result?.reason ?? "", /changed while waiting/);
});

test("the extension blocks or asks before Pi opens another spelling", async (t) => {
	const handler = await toolCallHandler(t);
	if (!handler) return t.skip("node has no module.registerHooks");
	const { ws, outside } = linkedWorkspace();
	const asked: string[] = [];
	const ctx = { cwd: ws, hasUI: true, ui: { confirm: async (_title: string, text: string) => (asked.push(text), false) } };
	const call = (toolName: string, path: string) => handler({ toolName, input: { path } }, ctx);

	for (const name of SPELLED) {
		for (const tool of ["read", "edit", "write", "ls"]) {
			assert.match((await call(tool, `${name}/notes.txt`))?.reason ?? "", /ambiguous/, `${tool} ${name}`);
		}
		assert.match((await call("write", `${name}/new.txt`))?.reason ?? "", /declined/, name);
	}
	assert.deepEqual(asked, SPELLED.map(() => `write ${join(outside, "new.txt")}`));
	assert.equal(await call("read", "a b/notes.txt"), undefined);
	assert.equal(await call("write", "new.txt"), undefined);
});

test("a link loop resolves to outside everything", () => {
	const root = mkdtempSync(join(tmpdir(), "magpie-pi-loop-"));
	symlinkSync(join(root, "b"), join(root, "a"));
	symlinkSync(join(root, "a"), join(root, "b"));
	assert.equal(policy.outsideWorkspace("a", root), true);
});

test("directory tools may not walk into a denied directory", () => {
	assert.ok(policy.treeDenied("~", cwd));
	assert.ok(policy.treeDenied("~/.config", cwd));
	assert.ok(policy.treeDenied("~/.ssh", cwd));
	assert.equal(policy.treeDenied(".", cwd), null);
	assert.equal(policy.treeDenied("src", cwd), null);
});

test("path rules match directories recursively and globs by segment", () => {
	assert.ok(pathMatches("~/.ssh/**", "~/.ssh/a/b/c", cwd));
	assert.ok(pathMatches("//**/.env", "/x/y/.env", cwd));
	assert.ok(!pathMatches("//**/.env", "/x/y/.envrc", cwd));
	assert.ok(pathMatches(".pi/**", ".pi/extensions/x.ts", cwd));
	assert.ok(!pathMatches(".pi/**", "src/.pi-notes", cwd));
});

test("the sandbox config carries the baseline's rules plus Pi's own configuration", () => {
	const config = policy.sandboxConfig(cwd);
	assert.deepEqual(config.network.allowedDomains, baseline.sandbox?.network?.allowedDomains);
	assert.ok(config.filesystem.denyRead.includes(homedir()));
	assert.ok(config.filesystem.allowRead.includes(cwd));
	assert.ok(config.filesystem.allowWrite.includes(cwd));
	assert.ok(config.filesystem.denyWrite.includes(join(homedir(), ".pi", "agent")));
	assert.ok(config.filesystem.denyWrite.includes(join(cwd, ".pi")));
	assert.ok(config.filesystem.denyWrite.includes(join(cwd, ".claude", "settings.json")));
	assert.ok(config.credentials.envVars.some((v) => v.name === "GH_TOKEN" && v.mode === "deny"));
});

test("sandboxed commands cannot read what the Read denies cover, .env files included", () => {
	const { denyRead } = policy.sandboxConfig(cwd).filesystem;
	for (const path of ["/**/.env", "/**/.env.local", "/**/.env.*.local"]) {
		assert.ok(denyRead.includes(path), `${path} missing from ${denyRead.join(", ")}`);
	}
	assert.ok(denyRead.includes(join(homedir(), ".gnupg", "private-keys-v1.d")));
});
