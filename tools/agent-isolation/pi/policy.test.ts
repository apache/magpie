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
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { type Baseline, candidates, pathMatches, Policy, segments, withReal, withSystemReal } from "./policy.ts";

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
