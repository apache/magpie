#!/usr/bin/env magpie-python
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
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Inventory a repository's readiness for agentic contributions.

Prints one JSON object: what is there (Magpie adoption, agent-instruction
files, skill directories and the project's own skills, harness config,
contributor docs, hooks, build entry points) and a list of ``checks``, each
``ok``, ``missing`` or ``improve`` with the evidence that decided it.

Read-only. It stats and reads files under the target root and nothing else:
it runs no repository code, never follows a symlink out of the root, and reads
at most ``MAX_READ`` bytes of any file. The same run serves a first-time
preparation and a later re-check: the checks that come back ``ok`` are what
an earlier run (or the maintainers) already did.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

MAX_READ = 512 * 1024

# Same marks optimize-agents-md and optimize-skill use.
INSTRUCTION_WARN_CHARS = 40_000
SKILL_BODY_BUDGET_TOKENS = 5_000
SKILL_ALWAYS_ON_BUDGET_TOKENS = 200

# Agent-instruction files, by the harness that reads them.
INSTRUCTION_FILES = {
    "AGENTS.md": "universal",
    "CLAUDE.md": "claude-code",
    ".claude/CLAUDE.md": "claude-code",
    "GEMINI.md": "gemini/antigravity",
    ".github/copilot-instructions.md": "github-copilot",
    ".cursorrules": "cursor (legacy)",
    ".windsurfrules": "windsurf",
    ".clinerules": "cline",
    "CONVENTIONS.md": "aider",
    ".junie/guidelines.md": "junie",
}
INSTRUCTION_DIRS = {
    ".cursor/rules": "cursor",
    ".kiro/steering": "kiro",
    ".github/instructions": "github-copilot",
    ".windsurf/rules": "windsurf",
}

# Mirrors plugins/magpie-setup/skills/setup/agents.md → The registry.
SKILL_DIRS = [
    ".agents/skills",
    ".claude/skills",
    ".github/skills",
    ".windsurf/skills",
    ".kiro/skills",
    ".grok/skills",
]

HARNESS_CONFIG = [
    ".claude/settings.json",
    ".claude/agents",
    ".claude/commands",
    ".mcp.json",
    ".codex",
    ".gemini/settings.json",
    ".vscode/mcp.json",
    ".cursor/mcp.json",
]

BUILD_FILES = [
    "Makefile",
    "package.json",
    "pyproject.toml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "Cargo.toml",
    "go.mod",
    "justfile",
    "tox.ini",
    "noxfile.py",
]

HOOK_FILES = [".pre-commit-config.yaml", "lefthook.yml", ".husky", ".lefthook.yml"]

DOC_CANDIDATES = {
    "readme": ["README.md", "README.rst", "README.txt", "README"],
    "contributing": [
        "CONTRIBUTING.md",
        "CONTRIBUTING.rst",
        ".github/CONTRIBUTING.md",
        "docs/CONTRIBUTING.md",
    ],
    "security": ["SECURITY.md", ".github/SECURITY.md", "docs/SECURITY.md"],
    "code_of_conduct": ["CODE_OF_CONDUCT.md", ".github/CODE_OF_CONDUCT.md"],
    "codeowners": ["CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS"],
    "pr_template": [
        ".github/pull_request_template.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
        "PULL_REQUEST_TEMPLATE.md",
        "docs/pull_request_template.md",
        ".github/PULL_REQUEST_TEMPLATE",
    ],
    "issue_templates": [".github/ISSUE_TEMPLATE"],
}

AI_POLICY_RE = re.compile(
    r"generated-by|generative (ai|tool)|ai[- ]assisted|large language model|\bllm\b|coding agent",
    re.IGNORECASE,
)
DISCLOSURE_RE = re.compile(r"generated|generative|\bai\b|agent", re.IGNORECASE)
IMPORT_RE = re.compile(r"^@(\S+)\s*$", re.MULTILINE)
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def tokens(chars: int) -> int:
    return chars // 4


class Repo:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def inside(self, path: Path) -> bool:
        try:
            path.resolve().relative_to(self.root)
        except ValueError:
            return False
        return True

    def path(self, rel: str) -> Path | None:
        """The path when it exists and resolves inside the root, else None."""
        p = self.root / rel
        if not (p.exists() or p.is_symlink()):
            return None
        return p

    def read(self, rel: str | Path) -> str | None:
        p = rel if isinstance(rel, Path) else self.root / rel
        if not p.is_file() or not self.inside(p):
            return None
        with p.open("rb") as fh:
            return fh.read(MAX_READ).decode("utf-8", errors="replace")

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()


def first_existing(repo: Repo, names: list[str]) -> str | None:
    for name in names:
        if repo.path(name) is not None:
            return name
    return None


def magpie_state(repo: Repo) -> dict:
    settings = repo.read(".claude/settings.json") or ""
    floor = []
    try:
        data = json.loads(settings) if settings else {}
        floor = sorted(k for k, v in data.get("enabledPlugins", {}).items() if v and k.startswith("magpie-"))
    except json.JSONDecodeError, AttributeError:
        pass
    overrides = repo.path(".apache-magpie-overrides")
    state = {
        "committed_lock": repo.path(".apache-magpie.lock") is not None,
        "overrides_dir": overrides is not None,
        "project_md": repo.path(".apache-magpie-overrides/project.md") is not None,
        "commit_attribution": repo.path(".apache-magpie-overrides/commit-attribution.toml") is not None,
        "own_evals": repo.path(".apache-magpie-overrides/evals") is not None,
        "settings_floor": floor,
        "snapshot": repo.path(".apache-magpie") is not None,
        "framework_checkout": repo.path("plugins/magpie-setup/skills/setup/SKILL.md") is not None,
    }
    state["adopted"] = bool(state["committed_lock"] or floor or state["framework_checkout"])
    return state


def instruction_files(repo: Repo) -> list[dict]:
    found = []
    for rel, harness in INSTRUCTION_FILES.items():
        p = repo.path(rel)
        if p is None:
            continue
        entry = {"path": rel, "harness": harness, "symlink": p.is_symlink()}
        if p.is_symlink():
            target = p.resolve()
            entry["target"] = repo.rel(target) if repo.inside(target) else "<outside the repository>"
        text = repo.read(rel)
        if text is not None:
            entry["chars"] = len(text)
            entry["tokens"] = tokens(len(text))
            entry["imports"] = IMPORT_RE.findall(text)
            entry["sha"] = hashlib.sha256(text.encode()).hexdigest()[:12]
        found.append(entry)
    for rel, harness in INSTRUCTION_DIRS.items():
        p = repo.path(rel)
        if p is not None and p.is_dir():
            files = sorted(f for f in p.rglob("*") if f.is_file())
            chars = sum(len(repo.read(f) or "") for f in files)
            found.append(
                {
                    "path": rel + "/",
                    "harness": harness,
                    "files": len(files),
                    "chars": chars,
                    "tokens": tokens(chars),
                }
            )
    return found


def nested_agents_md(repo: Repo) -> list[str]:
    skip = {".git", "node_modules", ".apache-magpie", ".venv", "venv", "dist", "build"}
    out = []
    for p in repo.root.rglob("AGENTS.md"):
        parts = p.relative_to(repo.root).parts
        if len(parts) > 1 and not skip.intersection(parts):
            out.append(repo.rel(p))
    return sorted(out)


def parse_frontmatter(text: str) -> dict[str, str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}
    fields: dict[str, str] = {}
    key = None
    for line in m.group(1).splitlines():
        km = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if km:
            key = km.group(1)
            fields[key] = km.group(2).strip()
        elif key and line.startswith((" ", "\t")):
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields


def skill_dirs(repo: Repo) -> tuple[list[dict], list[dict]]:
    dirs = []
    own: dict[str, list[dict]] = {}
    for rel in SKILL_DIRS:
        p = repo.path(rel)
        if p is None or not p.is_dir():
            continue
        magpie = 0
        own_here = []
        for child in sorted(p.iterdir()):
            if not (child / "SKILL.md").is_file():
                continue
            if child.name.startswith("magpie-"):
                magpie += 1
                continue
            own_here.append(child.name)
            relay = child.is_symlink()
            text = repo.read(child / "SKILL.md") if repo.inside(child) else None
            entry: dict = {"dir": rel, "relay": relay}
            if text is not None and not relay:
                fm = parse_frontmatter(text)
                always_on = sum(len(fm.get(k, "")) for k in ("name", "description", "when_to_use"))
                entry.update(
                    {
                        "body_tokens": tokens(len(text)),
                        "always_on_tokens": tokens(always_on),
                        "sha": hashlib.sha256(text.encode()).hexdigest()[:12],
                    }
                )
            own.setdefault(child.name, []).append(entry)
        dirs.append({"path": rel, "magpie_skills": magpie, "own_skills": own_here})
    skills = [{"name": n, "copies": c} for n, c in sorted(own.items())]
    return dirs, skills


def contributor_docs(repo: Repo) -> dict:
    docs: dict[str, object] = {k: first_existing(repo, v) for k, v in DOC_CANDIDATES.items()}
    contributing = docs["contributing"]
    pr_template = docs["pr_template"]
    policy_sources = [contributing, "AGENTS.md", pr_template]
    policy_hits = []
    for rel in policy_sources:
        text = repo.read(rel) if isinstance(rel, str) else None
        if text and AI_POLICY_RE.search(text):
            policy_hits.append(rel)
    if repo.path("docs/ai-contribution-policy.md") is not None:
        policy_hits.append("docs/ai-contribution-policy.md")
    docs["ai_policy_in"] = policy_hits
    pr = repo.read(pr_template) if isinstance(pr_template, str) else None
    docs["pr_template_disclosure"] = bool(pr and DISCLOSURE_RE.search(pr))
    return docs


def build_checks(inv: dict) -> list[dict]:
    checks = []

    def add(cid: str, status: str, evidence: str) -> None:
        checks.append({"id": cid, "status": status, "evidence": evidence})

    m = inv["magpie"]
    add(
        "magpie-adopted",
        "ok" if m["adopted"] else "missing",
        "floor/lock present"
        if m["adopted"]
        else "no .apache-magpie.lock and no magpie-* enabledPlugins floor",
    )
    add(
        "project-config",
        "ok" if m["project_md"] else "missing",
        ".apache-magpie-overrides/project.md" if m["project_md"] else "no committed project.md",
    )

    files = {f["path"]: f for f in inv["instruction_files"]}
    agents = files.get("AGENTS.md")
    if agents is None:
        add("agents-md", "missing", "no root AGENTS.md")
    elif agents.get("chars", 0) > INSTRUCTION_WARN_CHARS:
        add("agents-md", "improve", f"AGENTS.md is {agents['chars']:,} chars (> {INSTRUCTION_WARN_CHARS:,})")
    else:
        add("agents-md", "ok", f"AGENTS.md, ~{agents.get('tokens', 0):,} tokens")

    copies = []
    for path, f in files.items():
        if path == "AGENTS.md" or path.endswith("/"):
            continue
        linked = f["symlink"] and f.get("target") == "AGENTS.md"
        imports = "AGENTS.md" in f.get("imports", [])
        same = agents is not None and f.get("sha") == agents.get("sha")
        if same and not f["symlink"]:
            copies.append(f"{path} is a copy of AGENTS.md")
        elif not (linked or imports) and f.get("chars", 0) > 0:
            copies.append(f"{path} ({f['harness']}) is separate, ~{f.get('tokens', 0):,} tokens")
    rule_dirs = [p for p in files if p.endswith("/")]
    copies.extend(f"{p} carries separate rules" for p in rule_dirs)
    add("instructions-single-source", "improve" if copies else "ok", "; ".join(copies) or "one source")

    over = []
    for s in inv["own_skills"]:
        for c in s["copies"]:
            if c.get("body_tokens", 0) > SKILL_BODY_BUDGET_TOKENS:
                over.append(f"{c['dir']}/{s['name']} body ~{c['body_tokens']:,}")
            if c.get("always_on_tokens", 0) > SKILL_ALWAYS_ON_BUDGET_TOKENS:
                over.append(f"{c['dir']}/{s['name']} frontmatter ~{c['always_on_tokens']}")
    if inv["own_skills"]:
        add("own-skills-budget", "improve" if over else "ok", "; ".join(over) or "all under budget")

    drift = []
    for s in inv["own_skills"]:
        real = [c for c in s["copies"] if not c["relay"]]
        if len(real) > 1:
            shas = {c.get("sha") for c in real}
            kind = "identical copies" if len(shas) == 1 else "diverged copies"
            drift.append(f"{s['name']}: {kind} in {', '.join(c['dir'] for c in real)}")
    if inv["own_skills"]:
        add("skills-single-source", "improve" if drift else "ok", "; ".join(drift) or "one copy each")
        add(
            "own-skill-evals",
            "ok" if m["own_evals"] else "missing",
            "evals present" if m["own_evals"] else "project skills have no eval suite",
        )

    d = inv["docs"]
    for key, cid in (
        ("contributing", "contributing"),
        ("security", "security-policy"),
        ("codeowners", "codeowners"),
    ):
        add(cid, "ok" if d[key] else "missing", d[key] or f"no {key} file")
    add(
        "ai-policy",
        "ok" if d["ai_policy_in"] else "missing",
        ", ".join(d["ai_policy_in"]) or "no AI-assisted contribution guidance found",
    )
    if d["pr_template"]:
        add(
            "pr-disclosure",
            "ok" if d["pr_template_disclosure"] else "improve",
            d["pr_template"]
            + (" has a disclosure" if d["pr_template_disclosure"] else " has no Gen-AI disclosure"),
        )
    else:
        add("pr-disclosure", "missing", "no PR template")
    add(
        "commit-attribution",
        "ok" if m["commit_attribution"] else "missing",
        "commit-attribution.toml"
        if m["commit_attribution"]
        else "no committed commit-attribution convention",
    )
    add(
        "local-hooks",
        "ok" if inv["hooks"] else "missing",
        ", ".join(inv["hooks"]) or "no pre-commit / lefthook / husky config",
    )
    return checks


def inventory(root: Path) -> dict:
    repo = Repo(root)
    dirs, skills = skill_dirs(repo)
    inv = {
        "root": str(repo.root),
        "magpie": magpie_state(repo),
        "instruction_files": instruction_files(repo),
        "nested_agents_md": nested_agents_md(repo),
        "skill_dirs": dirs,
        "own_skills": skills,
        "harness_config": [c for c in HARNESS_CONFIG if repo.path(c) is not None],
        "build_files": [b for b in BUILD_FILES if repo.path(b) is not None],
        "hooks": [h for h in HOOK_FILES if repo.path(h) is not None],
        "workflows": sorted(
            repo.rel(p) for p in (repo.root / ".github/workflows").glob("*.y*ml") if repo.inside(p)
        ),
        "docs": contributor_docs(repo),
    }
    inv["checks"] = build_checks(inv)
    inv["mode"] = "update" if inv["magpie"]["adopted"] or repo.path("AGENTS.md") else "init"
    return inv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", nargs="?", default=".", help="repository root (default: .)")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if not root.is_dir():
        print(f"inventory: {root} is not a directory", file=sys.stderr)
        return 2
    json.dump(inventory(root), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
