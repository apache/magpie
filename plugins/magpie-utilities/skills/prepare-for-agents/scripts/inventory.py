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

Read-only, and confined to the target root. It runs no repository code. Every
path is resolved before it is used: a symlink that is broken, loops, or leaves
the root is never read, listed or walked into, and is reported under
``skipped_links`` instead. Directory walks do not follow symlinks, stop after
``MAX_FILES`` files, and read at most ``MAX_READ`` bytes of any file.

The same run serves a first-time preparation and a later re-check: the checks
that come back ``ok`` are what an earlier run (or the maintainers) already did.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

MAX_READ = 512 * 1024
MAX_FILES = 2_000
# The nested-AGENTS.md scan walks the whole tree (generated and vendored
# directories pruned), so it gets a larger cap of its own.
NESTED_SCAN_LIMIT = 200_000
CHARS_PER_TOKEN = 4

# The marks optimize-agents-md and optimize-skill use.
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

HOOK_FILES = [".pre-commit-config.yaml", "lefthook.yml", ".lefthook.yml", ".husky"]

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
        "docs/PULL_REQUEST_TEMPLATE",
        "PULL_REQUEST_TEMPLATE",
    ],
    "issue_templates": [".github/ISSUE_TEMPLATE"],
}

EVALS_DIR = ".apache-magpie-overrides/evals"

AI_POLICY_RE = re.compile(
    r"generated-by|generative (ai|tool)|ai[- ]assisted|large language model|\bllm\b|coding agent",
    re.IGNORECASE,
)
DISCLOSURE_RE = re.compile(r"generated|generative|\bai\b|agent", re.IGNORECASE)
IMPORT_RE = re.compile(r"^@([^\s\x00]+)\s*$", re.MULTILINE)
# Same shapes as optimize-skill's scripts/measure_skill.py, so the two agree on
# what counts against the budgets.
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
PREFLIGHT_RE = re.compile(r"<!-- BEGIN MAGPIE PREFLIGHT.*?<!-- END MAGPIE PREFLIGHT -->\n?", re.DOTALL)


def tokens(chars: int) -> int:
    return chars // CHARS_PER_TOKEN


def scalar(frontmatter: str, key: str) -> str:
    """One frontmatter value, plain or block (``key: |`` / ``key: >-``)."""
    m = re.search(rf"^{key}:[ \t]*(\|[-+]?|>[-+]?)?[ \t]*(.*)$", frontmatter, re.M)
    if not m:
        return ""
    if not m.group(1):
        return m.group(2).strip().strip("'\"")
    body: list[str] = []
    for line in frontmatter[m.end() :].split("\n")[1:]:
        if line.strip() and not line[:1].isspace():
            break
        body.append(line)
    return "\n".join(body).strip()


def measure_skill(text: str) -> tuple[int, int]:
    """(always-on tokens, body tokens), as optimize-skill measures them."""
    text = text.replace("\r\n", "\n")
    m = FRONTMATTER_RE.match(text)
    if not m:
        return 0, tokens(len(text))
    fm = m.group(1)
    always_on = len(scalar(fm, "name")) + 2 + len(scalar(fm, "description"))
    when_to_use = scalar(fm, "when_to_use")
    if when_to_use:
        always_on += 3 + len(when_to_use)
    body = PREFLIGHT_RE.sub("", text[m.end() :])
    return tokens(always_on), tokens(len(body))


class Repo:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.skipped: dict[str, str] = {}

    def resolve(self, p: Path) -> Path | None:
        try:
            return p.resolve(strict=True)
        except OSError, RuntimeError:
            return None

    def inside(self, p: Path) -> bool:
        real = self.resolve(p)
        return real is not None and real.is_relative_to(self.root)

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def _skip(self, p: Path) -> None:
        reason = "broken or looping link" if self.resolve(p) is None else "points outside the repository"
        self.skipped.setdefault(self.rel(p) if p.is_relative_to(self.root) else str(p), reason)

    def path(self, rel: str) -> Path | None:
        """The path when it exists and resolves inside the root, else None.

        A link that is broken, loops or leaves the root is recorded in
        ``skipped`` and treated as absent.
        """
        p = self.root / rel
        if not (p.exists() or p.is_symlink()):
            return None
        if not self.inside(p):
            self._skip(p)
            return None
        return p

    def child(self, p: Path, record: bool = True) -> Path | None:
        """A directory entry, under the same rule as ``path``."""
        if not self.inside(p):
            if record:
                self._skip(p)
            return None
        return p

    def files(
        self,
        directory: Path,
        prune: frozenset[str] = frozenset(),
        limit: int = MAX_FILES,
        record: bool = True,
    ) -> list[Path]:
        """Regular files under a directory, capped at ``limit``.

        Symlinked directories are never followed, and a subdirectory holding
        its own ``.git`` (a nested checkout, worktree or submodule) is a
        different repository and is not walked.
        """
        out: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(directory, followlinks=False):
            base = Path(dirpath)
            for d in dirnames:
                if (base / d).is_symlink():
                    self.child(base / d, record)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in prune and not (base / d).is_symlink() and not (base / d / ".git").exists()
            )
            for name in sorted(filenames):
                f = base / name
                if self.child(f, record) is not None and f.is_file():
                    out.append(f)
                if len(out) >= limit:
                    return out
        return out

    def read(self, rel: str | Path) -> str | None:
        p = rel if isinstance(rel, Path) else self.root / rel
        if not self.inside(p) or not p.is_file():
            return None
        with p.open("rb") as fh:
            return fh.read(MAX_READ).decode("utf-8", errors="replace").replace("\r\n", "\n")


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
        # A settings file that is not a JSON object declares no floor; the
        # `magpie-adopted` check then reports the repository as not adopted.
        floor = []
    state = {
        "committed_lock": repo.path(".apache-magpie.lock") is not None,
        "overrides_dir": repo.path(".apache-magpie-overrides") is not None,
        "project_md": repo.path(".apache-magpie-overrides/project.md") is not None,
        "commit_attribution": repo.path(".apache-magpie-overrides/commit-attribution.toml") is not None,
        "settings_floor": floor,
        "snapshot": repo.path(".apache-magpie") is not None,
        "framework_checkout": repo.path("plugins/magpie-setup/skills/setup/SKILL.md") is not None,
    }
    state["adopted"] = bool(state["committed_lock"] or floor or state["framework_checkout"])
    return state


def instruction_files(repo: Repo) -> list[dict]:
    agents_path = repo.path("AGENTS.md")
    agents = repo.resolve(agents_path) if agents_path is not None else None
    found = []
    for rel, harness in INSTRUCTION_FILES.items():
        p = repo.path(rel)
        if p is None:
            continue
        entry: dict = {"path": rel, "harness": harness, "symlink": p.is_symlink()}
        real = repo.resolve(p)
        if p.is_symlink() and real is not None:
            entry["target"] = repo.rel(real)
        text = repo.read(p)
        if text is not None:
            imports = IMPORT_RE.findall(text)
            entry["chars"] = len(text)
            entry["tokens"] = tokens(len(text))
            entry["imports"] = imports
            entry["imports_agents_md"] = agents is not None and any(
                repo.inside(p.parent / imp) and repo.resolve(p.parent / imp) == agents for imp in imports
            )
            entry["links_agents_md"] = agents is not None and p.is_symlink() and real == agents
            entry["sha"] = hashlib.sha256(text.encode()).hexdigest()[:12]
        found.append(entry)
    for rel, harness in INSTRUCTION_DIRS.items():
        p = repo.path(rel)
        if p is not None and p.is_dir():
            files = repo.files(p)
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
    prune = frozenset({".git", "node_modules", ".apache-magpie", ".venv", "venv", "dist", "build", "target"})
    found = repo.files(repo.root, prune=prune, limit=NESTED_SCAN_LIMIT, record=False)
    return sorted(repo.rel(p) for p in found if p.name == "AGENTS.md" and p.parent != repo.root)


def tree_sha(repo: Repo, directory: Path) -> str | None:
    """One hash over every file of a skill, so helper scripts count as well.

    Every byte of every file is hashed, and so is the target of every link
    inside the skill. A skill with more than ``MAX_FILES`` files gets ``None``:
    a partial hash could call two different copies identical.
    """
    files = repo.files(directory, limit=MAX_FILES + 1, record=False)
    if len(files) > MAX_FILES:
        return None
    h = hashlib.sha256()
    for f in files:
        h.update(b"F" + f.relative_to(directory).as_posix().encode() + b"\0")
        with f.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                h.update(chunk)
    for dirpath, dirnames, filenames in os.walk(directory, followlinks=False):
        for name in sorted(dirnames + filenames):
            link = Path(dirpath) / name
            if link.is_symlink():
                h.update(b"L" + link.relative_to(directory).as_posix().encode() + b"\0")
                h.update(os.readlink(link).encode() + b"\0")
    return h.hexdigest()[:12]


def skill_dirs(repo: Repo) -> tuple[list[dict], list[dict]]:
    """Skill directories, and the project's own skills grouped by real source.

    A copy is identified by where it resolves, not by whether it is a link:
    two entries resolving to one directory are one source, and a skill
    directory that is itself a link to another listed one is reported as an
    alias and not scanned again (its entries are the other directory's).
    """
    scanned: dict[Path, str] = {}
    dirs = []
    own: dict[str, list[dict]] = {}
    sources: dict[str, dict] = {}
    for rel in SKILL_DIRS:
        p = repo.path(rel)
        if p is None or not p.is_dir():
            continue
        real = repo.resolve(p)
        assert real is not None
        if real in scanned:
            dirs.append({"path": rel, "alias_of": scanned[real]})
            continue
        scanned[real] = rel
        magpie = 0
        own_here = []
        for entry in sorted(p.iterdir()):
            child = repo.child(entry)
            if child is None:
                continue
            skill_md = child / "SKILL.md"
            if not skill_md.exists() and not skill_md.is_symlink():
                continue
            if repo.child(skill_md) is None or not skill_md.is_file():
                continue
            if entry.name.startswith("magpie-"):
                magpie += 1
                continue
            src = repo.resolve(child)
            assert src is not None
            src_rel = repo.rel(src)
            own_here.append(entry.name)
            own.setdefault(entry.name, []).append(
                {"dir": rel, "relay": entry.is_symlink(), "source": src_rel}
            )
            if src_rel not in sources:
                always_on, body = measure_skill(repo.read(src / "SKILL.md") or "")
                sources[src_rel] = {
                    "path": src_rel,
                    "always_on_tokens": always_on,
                    "body_tokens": body,
                    "sha": tree_sha(repo, src),
                }
        dirs.append({"path": rel, "magpie_skills": magpie, "own_skills": own_here})
    skills = []
    for name, copies in sorted(own.items()):
        srcs = sorted({c["source"] for c in copies})
        skills.append({"name": name, "copies": copies, "sources": [sources[s] for s in srcs]})
    return dirs, skills


def eval_targets(repo: Repo) -> set[str]:
    """The SKILL.md files an adopter's eval suites point at, as real repository paths.

    A ``skill_md`` that does not resolve to a file inside the root covers nothing.
    """
    p = repo.path(EVALS_DIR)
    names: set[str] = set()
    if p is None or not p.is_dir():
        return names
    for f in repo.files(p):
        if f.name != "step-config.json":
            continue
        try:
            skill_md = json.loads(repo.read(f) or "{}").get("skill_md", "")
        except json.JSONDecodeError, AttributeError:
            continue
        if not isinstance(skill_md, str) or not skill_md or "\x00" in skill_md:
            continue
        target = repo.root / skill_md
        real = repo.resolve(target) if repo.inside(target) else None
        if real is not None and real.is_file():
            names.add(repo.rel(real))
    return names


def contributor_docs(repo: Repo) -> dict:
    docs: dict[str, object] = {k: first_existing(repo, v) for k, v in DOC_CANDIDATES.items()}
    contributing = docs["contributing"]
    pr_template = docs["pr_template"]

    templates: list[Path] = []
    if isinstance(pr_template, str):
        p = repo.root / pr_template
        templates = [f for f in repo.files(p) if f.suffix.lower() == ".md"] if p.is_dir() else [p]

    policy_hits = []
    for rel in (contributing, "AGENTS.md"):
        text = repo.read(rel) if isinstance(rel, str) else None
        if text and AI_POLICY_RE.search(text):
            policy_hits.append(rel)
    for t in templates:
        text = repo.read(t)
        if text and AI_POLICY_RE.search(text):
            policy_hits.append(repo.rel(t))
    if repo.path("docs/ai-contribution-policy.md") is not None:
        policy_hits.append("docs/ai-contribution-policy.md")
    docs["ai_policy_in"] = policy_hits
    docs["pr_templates"] = [repo.rel(t) for t in templates]
    docs["pr_templates_without_disclosure"] = [
        repo.rel(t) for t in templates if not DISCLOSURE_RE.search(repo.read(t) or "")
    ]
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
        ".apache-magpie-overrides/project.md"
        if m["project_md"]
        else "no committed .apache-magpie-overrides/project.md (a personal-layer copy configures only its owner)",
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
        if path == "AGENTS.md":
            continue
        if path.endswith("/"):
            if f["chars"] > 0:
                copies.append(f"{path} carries separate rules ({f['files']} files, ~{f['tokens']:,} tokens)")
            continue
        linked = f.get("links_agents_md", False)
        same = agents is not None and f.get("sha") == agents.get("sha")
        if same and not f["symlink"]:
            copies.append(f"{path} is a copy of AGENTS.md")
        elif not (linked or f.get("imports_agents_md")) and f.get("chars", 0) > 0:
            copies.append(f"{path} ({f['harness']}) is separate, ~{f.get('tokens', 0):,} tokens")
    add("instructions-single-source", "improve" if copies else "ok", "; ".join(copies) or "one source")

    skills = inv["own_skills"]
    if skills:
        over = []
        for s in skills:
            for src in s["sources"]:
                if src["body_tokens"] > SKILL_BODY_BUDGET_TOKENS:
                    over.append(f"{src['path']} body ~{src['body_tokens']:,}")
                if src["always_on_tokens"] > SKILL_ALWAYS_ON_BUDGET_TOKENS:
                    over.append(f"{src['path']} frontmatter ~{src['always_on_tokens']}")
        add("own-skills-budget", "improve" if over else "ok", "; ".join(over) or "all under budget")

        drift = []
        for s in skills:
            if len(s["sources"]) > 1:
                shas = [x["sha"] for x in s["sources"]]
                if None in shas:
                    kind = "copies too large to compare in full"
                elif len(set(shas)) == 1:
                    kind = "identical copies"
                else:
                    kind = "diverged copies"
                drift.append(f"{s['name']}: {kind} at {', '.join(x['path'] for x in s['sources'])}")
        add("skills-single-source", "improve" if drift else "ok", "; ".join(drift) or "one source each")

        targets = set(inv["eval_targets"])
        without = [
            s["name"] for s in skills if not any(f"{src['path']}/SKILL.md" in targets for src in s["sources"])
        ]
        add(
            "own-skill-evals",
            "missing" if without else "ok",
            f"no eval suite for: {', '.join(without)}" if without else "every project skill has a suite",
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
    if not d["pr_templates"]:
        add("pr-disclosure", "missing", "no PR template")
    elif d["pr_templates_without_disclosure"]:
        add(
            "pr-disclosure",
            "improve",
            "no Gen-AI disclosure in " + ", ".join(d["pr_templates_without_disclosure"]),
        )
    else:
        add("pr-disclosure", "ok", "disclosure in " + ", ".join(d["pr_templates"]))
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
    if inv["skipped_links"]:
        add(
            "links-inside-repo",
            "improve",
            "; ".join(f"{p}: {why}" for p, why in sorted(inv["skipped_links"].items())),
        )
    return checks


def inventory(root: Path) -> dict:
    repo = Repo(root)
    dirs, skills = skill_dirs(repo)
    workflows_dir = repo.path(".github/workflows")
    inv = {
        "root": str(repo.root),
        "magpie": magpie_state(repo),
        "instruction_files": instruction_files(repo),
        "nested_agents_md": nested_agents_md(repo),
        "skill_dirs": dirs,
        "own_skills": skills,
        "eval_targets": sorted(eval_targets(repo)),
        "harness_config": [c for c in HARNESS_CONFIG if repo.path(c) is not None],
        "build_files": [b for b in BUILD_FILES if repo.path(b) is not None],
        "hooks": [h for h in HOOK_FILES if repo.path(h) is not None],
        "workflows": (
            [repo.rel(f) for f in repo.files(workflows_dir) if f.suffix in (".yml", ".yaml")]
            if workflows_dir is not None and workflows_dir.is_dir()
            else []
        ),
        "docs": contributor_docs(repo),
    }
    inv["skipped_links"] = dict(repo.skipped)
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
