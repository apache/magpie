// SPDX-License-Identifier: Apache-2.0
//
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

import {
  ALWAYS_SCANNED_TERMS,
  CANONICAL_FORBIDDEN_TERMS,
  type CanonicalForbiddenTerm,
  FRAMEWORK_ALLOWED_TERMS,
  FRAMEWORK_IDENTIFIERS,
  FRAMEWORK_REPO,
} from './forbidden-terms.js';
import { register as registerSecurityTriageQueuePane } from './security-triage-queue-pane.js';
import { register as registerScanCurationPane } from './scan-curation-pane.js';
import {
  getImportMdState,
  observeImportMdBashCommand,
  renderImportMdAbovePrompt,
  setImportMdState,
} from './import-md-progress-band.js';

/**
 * Single canonical forbidden-term regexes for public surfaces, derived directly
 * from DEFAULT_TERMS in tools/vcs/src/magpie_vcs/publication.py.
 */
export const FORBIDDEN_TERM_RULES: ReadonlyArray<{ name: string; pattern: RegExp }> =
  CANONICAL_FORBIDDEN_TERMS.map((term: CanonicalForbiddenTerm) => ({
    name: term.name,
    pattern: new RegExp(term.pattern, term.flags),
  }));

/**
 * Whether a parsed command's repository is redirected away from the directory it
 * runs in (`--git-dir` / `--work-tree`, `GIT_DIR`, a wrapper, `bash -c` / `eval`, or
 * an earlier `cd` on the same line), so the directory's remote cannot identify it.
 */
export function isRepoContextRedirected(
  parsed: { commandType: string },
  isRedirectedByPriorCommand: boolean
): boolean {
  return (
    parsed.commandType.includes('git-dir') ||
    parsed.commandType.includes('work-tree') ||
    parsed.commandType.includes('GIT_DIR') ||
    parsed.commandType.includes('wrapped') ||
    // `bash -c '...'` and `eval '...'` can cd or set GIT_DIR inside the string before git / gh runs
    parsed.commandType.includes('invoking git/gh') ||
    isRedirectedByPriorCommand
  );
}

/*
 * The framework's own repository, and the exact framework identifiers whose name happens to
 * contain a forbidden term (`\bCVEs?\b` matches inside `cve-allocate`, since `-` is a word
 * boundary). Both are generated from tools/vcs/src/magpie_vcs/publication.py, which
 * vetted-op-git git-pr-create reads too.
 *
 * The identifiers are ignored only on a command that targets FRAMEWORK_REPO: a framework PR,
 * issue or commit has to name its own skills and tools, which its public tree and diffs show
 * anyway. On any other repository they still block: in an adopter's public PR, a skill name such
 * as `security-cve-allocate` would itself reveal the security context. The list is exact names,
 * never a pattern or a phrase, and matching is case-sensitive, so no term is relaxed by it;
 * ALWAYS_SCANNED_TERMS (a CVE id, security-fix framing) are scanned on the text as written.
 *
 * On the same framework target only, the labels in FRAMEWORK_ALLOWED_TERMS (the bare word `CVE`
 * and its plural) are not reported: the framework builds the tooling for these records and has
 * to name them. A CVE id, security-fix framing and every other term still block there, and on
 * any other repository the bare word still blocks.
 */
export { ALWAYS_SCANNED_TERMS, FRAMEWORK_ALLOWED_TERMS, FRAMEWORK_IDENTIFIERS, FRAMEWORK_REPO };

/** The labels a framework-target scan skips: FRAMEWORK_ALLOWED_TERMS, never an always-scanned one. */
const FRAMEWORK_SKIPPED_TERMS: ReadonlySet<string> = new Set(
  FRAMEWORK_ALLOWED_TERMS.filter((label) => !ALWAYS_SCANNED_TERMS.includes(label)),
);

const FRAMEWORK_IDENTIFIER_RULES: ReadonlyArray<RegExp> = [...FRAMEWORK_IDENTIFIERS]
  .sort((a, b) => b.length - a.length)
  .map((id) => {
    const escaped = id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    // A whole identifier only: not preceded or followed by another name character,
    // so `cve-tool` is not cut out of `cve-tool-x` and `xcve-allocate` stays intact.
    return new RegExp(`(?<![A-Za-z0-9_:-])${escaped}(?![A-Za-z0-9_-])`, 'g');
  });

/** Replaces each exact framework identifier with a space; everything else is left as is. */
export function stripFrameworkIdentifiers(text: string): string {
  let out = text;
  for (const rule of FRAMEWORK_IDENTIFIER_RULES) {
    out = out.replace(rule, ' ');
  }
  return out;
}

/**
 * Finds all unique forbidden embargo terms that appear in the candidate text.
 *
 * With `frameworkTarget`, exact framework identifiers ({@link FRAMEWORK_IDENTIFIERS})
 * are removed first, except for {@link ALWAYS_SCANNED_TERMS}; callers set it only for a command
 * aimed at {@link FRAMEWORK_REPO}. With `frameworkWords` as well, the labels in
 * {@link FRAMEWORK_ALLOWED_TERMS} are not reported: that relaxes a real term, not only exact
 * names, so callers set it only when the target is also trusted (a simple gh command that no
 * environment or earlier segment can steer elsewhere).
 */
export function findForbiddenTerms(
  text: string,
  options?: { frameworkTarget?: boolean; frameworkWords?: boolean },
): string[] {
  if (!text || typeof text !== 'string') {
    return [];
  }

  const frameworkTarget = Boolean(options?.frameworkTarget);
  const frameworkWords = frameworkTarget && Boolean(options?.frameworkWords);
  const scanned = frameworkTarget ? stripFrameworkIdentifiers(text) : text;
  const matched: string[] = [];
  for (const rule of FORBIDDEN_TERM_RULES) {
    if (frameworkWords && FRAMEWORK_SKIPPED_TERMS.has(rule.name)) {
      continue;
    }
    // A CVE id and security-fix framing are matched on the text as written, so cutting out a
    // framework identifier can never hide one.
    const subject = ALWAYS_SCANNED_TERMS.includes(rule.name) ? text : scanned;
    if (rule.pattern.test(subject)) {
      matched.push(rule.name);
    }
  }

  return matched;
}

export type FileReader = (filePath: string) => Promise<string | null | undefined>;

export interface ProjectRepos {
  trackerRepo?: string;
  upstreamRepo?: string;
  upstreamClonePath?: string;
}

/**
 * Cleans and validates a repository slug (owner/repo).
 * Filters out placeholders, TODOs, comments, and non-slug text like "not used".
 * The value is its first word, without any `?query`, `#fragment` or trailing `/`, and a trailing
 * `.git` is dropped (GitHub gives no repository a name ending in `.git`). After a URL scheme or an
 * scp-like `user@host:` (`user@` optional) the next segment is the host, without any `:port`;
 * otherwise a first segment with a dot is the host (a GitHub owner has none). Only an
 * `owner/name` path on github.com, or on no host, is that plain `owner/name`. A host without a dot
 * before a single segment (`https://gitserver/proj`, `git@gitserver:proj`) gives no value, since
 * `gitserver/proj` would read as a plain `owner/name`. A value with an empty segment (`see:`,
 * `org//proj`), or with neither a host nor a slash (`TBD`), gives no value either. Anything else
 * keeps its host and path (`ghe.example.com/org/proj`, `git@ghe.example.com:proj`, `github.com/org`,
 * `org/proj/tree/main`), which is not a plain slug
 * (isPlainSlug), so no lookup reads it, since the hook cannot tell which repository it names; it is
 * compared by its last segment only.
 */
export function cleanRepoSlug(raw: string | undefined): string | undefined {
  if (!raw || typeof raw !== 'string') {
    return undefined;
  }
  const trimmed = raw.trim().replace(/^[`'"]+|[`'"]+$/g, '').trim().toLowerCase();
  if (
    trimmed.startsWith('todo') ||
    trimmed.startsWith('<') ||
    trimmed.startsWith('not used') ||
    trimmed.startsWith('not_used') ||
    trimmed === 'none' ||
    trimmed === 'n/a' ||
    trimmed === '-'
  ) {
    return undefined;
  }
  let path = (trimmed.split(/[\s,]/)[0] ?? '').replace(/[?#].*$/, '').replace(/\/+$/, '');
  let host: string | undefined;
  const url = path.match(/^(?:https?|ssh|git):\/\/(?:[^@/]*@)?([^/]*)\/?(.*)$/);
  // scp-like syntax, as git reads it: a colon before the first slash.
  const scp = url ? undefined : path.match(/^(?:[^@/:]*@)?([^/:]+):(.*)$/);
  if (url) {
    host = url[1]?.replace(/:\d*$/, '');
    path = url[2] ?? '';
  } else if (scp) {
    host = scp[1];
    path = scp[2] ?? '';
  } else if (!path.includes('/')) {
    return undefined;
  }
  const segments = path.split('/');
  if (segments.some((segment) => segment === '')) {
    return undefined;
  }
  // A GitHub owner has no dot, so a first segment with one is a host.
  if (host === undefined && segments[0]?.includes('.')) {
    host = segments.shift();
  }
  const name = (segments.pop() ?? '').replace(/\.git$/, '');
  if (!name) {
    return undefined;
  }
  // A host without a dot before a single segment would read as a plain owner/name.
  if (host !== undefined && !host.includes('.') && segments.length === 0) {
    return undefined;
  }
  segments.push(name);
  const slug = segments.join('/');
  return host === undefined || (host === 'github.com' && segments.length === 2) ? slug : `${host}/${slug}`;
}

/**
 * Parses project manifest or user config content (Markdown table or YAML syntax)
 * to extract tracker_repo, upstream_repo, and environment.upstream_clone.
 */
export function parseProjectManifest(content: string): ProjectRepos {
  const result: ProjectRepos = {};
  if (!content || typeof content !== 'string') {
    return result;
  }

  // Markdown table row: | `?tracker_repo`? | `?<slug>`? |
  const trackerMatch =
    content.match(/\|\s*`?tracker_repo`?\s*\|\s*`?([^`|\r\n]+)`?/i) ??
    content.match(/^\s*tracker_repo:\s*`?([^`\r\n#]+)`?/im);
  const trackerSlug = cleanRepoSlug(trackerMatch?.[1]);
  if (trackerSlug) {
    result.trackerRepo = trackerSlug;
  }

  // Markdown table row: | `?upstream_repo`? | `?<slug>`? |
  const upstreamMatch =
    content.match(/\|\s*`?upstream_repo`?\s*\|\s*`?([^`|\r\n]+)`?/i) ??
    content.match(/^\s*upstream_repo:\s*`?([^`\r\n#]+)`?/im);
  const upstreamSlug = cleanRepoSlug(upstreamMatch?.[1]);
  if (upstreamSlug) {
    result.upstreamRepo = upstreamSlug;
  }

  // user.md declares environment.upstream_clone or upstream_clone as a filesystem path
  const upstreamCloneMatch =
    content.match(/\|\s*`?(?:environment\.)?upstream_clone`?\s*\|\s*`?([^`|\r\n]+)`?/i) ??
    content.match(/^\s*(?:environment\.)?upstream_clone:\s*`?([^`\r\n#]+)`?/im) ??
    content.match(/^\s*upstream_clone:\s*`?([^`\r\n#]+)`?/im);
  if (upstreamCloneMatch?.[1]) {
    const rawPath = upstreamCloneMatch[1].trim().replace(/^[`'"]+|[`'"]+$/g, '').trim();
    if (rawPath && !rawPath.startsWith('TODO') && !rawPath.startsWith('<')) {
      result.upstreamClonePath = rawPath;
    }
  }

  return result;
}

/**
 * Resolves repository identity from <project-config>/project.md and user.md in precedence order:
 * 1. .apache-magpie-local/project.md
 * 2. .git/apache-magpie/project.md (and worktree common dir)
 * 3. .apache-magpie-overrides/project.md
 * 4. ../.apache-magpie-overrides/project.md (if in sibling directory)
 * 5. user.md layers (including ~/.config/apache-magpie/user.md with $HOME expanded)
 *
 * The agent can write every one of these files, so their values may only widen the scan
 * (`upstream_clone` marks a directory as upstream, `upstream_repo` adds an upstream).
 * Nothing they say exempts a command: see {@link verifyProject}.
 */
export async function resolveProjectConfig(
  readFile?: FileReader,
  cwd?: string,
  env?: { [key: string]: string | undefined }
): Promise<ProjectRepos> {
  if (!readFile) {
    return {};
  }

  const prefix = cwd ? `${cwd.replace(/[\\/]+$/, '')}/` : '';
  // Read the host's process environment without depending on Node typings: mods may run
  // where no `process` global exists, and then only `env` (or nothing) supplies HOME.
  const procEnv = (globalThis as { process?: { env?: { [key: string]: string | undefined } } }).process?.env;
  const homeDir = (env?.HOME || procEnv?.HOME || procEnv?.USERPROFILE || '').replace(/[\\/]+$/, '');

  const candidatePaths = [
    `${prefix}.apache-magpie-local/project.md`,
    `${prefix}.git/apache-magpie/project.md`,
    `${prefix}.apache-magpie-overrides/project.md`,
    '.apache-magpie-local/project.md',
    '.git/apache-magpie/project.md',
    '.apache-magpie-overrides/project.md',
    '../.apache-magpie-local/project.md',
    '../.apache-magpie-overrides/project.md',
    `${prefix}.apache-magpie-local/user.md`,
    `${prefix}.apache-magpie-overrides/user.md`,
    '.apache-magpie-local/user.md',
    '.apache-magpie-overrides/user.md',
  ];

  if (homeDir) {
    candidatePaths.push(`${homeDir}/.config/apache-magpie/user.md`);
  }
  candidatePaths.push('~/.config/apache-magpie/user.md');

  // Check git worktree gitdir pointer
  try {
    const gitFilePath = `${prefix}.git`;
    const gitFileContent = await readFile(gitFilePath);
    if (gitFileContent && typeof gitFileContent === 'string') {
      // The capture group is `+`, so it is a non-empty string whenever the pattern matches.
      const gitDirTarget = gitFileContent.match(/gitdir:\s*([^\r\n]+)/i)?.[1];
      if (gitDirTarget) {
        const resolvedGitDir = resolvePath(cwd, gitDirTarget.trim());
        // In a worktree, gitdir is <commondir>/worktrees/<name>; the common dir is two levels up
        const commonDir = resolvedGitDir.replace(/[\\/]worktrees[\\/][^\\/]+$/, '');
        candidatePaths.unshift(`${commonDir}/apache-magpie/project.md`);
      }
    }
  } catch {
    // Continue
  }

  let merged: ProjectRepos = {};

  for (const path of candidatePaths) {
    try {
      const content = await readFile(path);
      if (content && typeof content === 'string') {
        const repos = parseProjectManifest(content);
        if (repos.trackerRepo && !merged.trackerRepo) {
          merged.trackerRepo = repos.trackerRepo;
        }
        if (repos.upstreamRepo && !merged.upstreamRepo) {
          merged.upstreamRepo = repos.upstreamRepo;
        }
        if (repos.upstreamClonePath && !merged.upstreamClonePath) {
          // Expand ~ in upstreamClonePath if needed
          let clonePath = repos.upstreamClonePath;
          if (clonePath.startsWith('~/') && homeDir) {
            clonePath = `${homeDir}/${clonePath.slice(2)}`;
          }
          merged.upstreamClonePath = clonePath;
        }
        if (merged.trackerRepo && merged.upstreamRepo && merged.upstreamClonePath) {
          return merged;
        }
      }
    } catch {
      // Continue to next candidate
    }
  }

  return merged;
}

/** What a lookup command exited with; the shape of `$.process.run`'s result. */
export interface CommandRunResult {
  exitCode: number;
  stdout: string;
}

/** Runs a command by its argument vector, no shell: `$.process.run` in the hook. */
export type CommandRunner = (
  argv: readonly string[],
  init?: { cwd?: string; env?: Record<string, string>; timeoutMs?: number }
) => Promise<CommandRunResult>;

/**
 * Milliseconds all lookups of one evaluation may take together, as LOOKUP_BUDGET in
 * plugins/magpie-security/skills/issue-fix/guards/security_language.py. Out of time, no exemption.
 */
export const LOOKUP_BUDGET_MS = 4000;

const MANIFEST_PATH = '.apache-magpie-overrides/project.md';
const MANIFEST_SLUG_RE = /^[a-z0-9][a-z0-9._-]*\/[a-z0-9][a-z0-9._-]*$/;
/**
 * The most distinct repositories, and the most upstreams, whose names the unrelated pass looks up
 * (githubRepositoryNames); with more, the command is scanned.
 */
export const MAX_NAMED_REPOSITORIES = 4;
/** The `--jq` filter of the lookup for the names GitHub gives a repository (githubRepositoryNames). */
const REPOSITORY_NAMES_JQ = '[.full_name, .parent.full_name, .source.full_name]';

/**
 * Whether a repository is written as a plain `owner/name`, the only form whose name the hook
 * compares: gh also takes `HOST/OWNER/REPO`, URLs and `owner/name.git`, which name the same
 * repository under another spelling, so such a target is scanned, never exempt. `owner/name.wiki`
 * is the wiki of `owner/name`, so it is not plain either, and neither is an owner with a dot
 * (`github.com/org`, `ghe.example.com/proj`), which names a host, never a GitHub owner.
 */
export function isPlainSlug(repo: string): boolean {
  return (
    MANIFEST_SLUG_RE.test(repo) && !repo.split('/')[0]?.includes('.') && !repo.endsWith('.git') && !repo.endsWith('.wiki')
  );
}

/**
 * The options of the hook's own `git` lookups, before the subcommand. The directory is the
 * agent's choice, so its `.git/config` may be crafted, and the lookups run on the host, outside
 * the sandbox: the `-c` pins turn off the repository config git would act on by running a
 * program (`_GIT_SAFE_CONFIG` in tools/agent-guard/src/agent_guard/__init__.py, plus the `ext`
 * and `file` transports, which a repository's own `protocol.<name>.allow` would otherwise
 * re-enable), and `--no-lazy-fetch` keeps a partial clone from fetching a missing object from its
 * promisor remote. git before 2.44 does not know that option and exits with an error, so the
 * lookup fails and the command is scanned.
 */
export const GIT_SAFE_OPTIONS: readonly string[] = [
  '-c',
  'core.fsmonitor=false',
  '-c',
  `core.hooksPath=${(globalThis as { process?: { platform?: string } }).process?.platform === 'win32' ? 'NUL' : '/dev/null'}`,
  '-c',
  'core.sshCommand=ssh',
  '-c',
  'protocol.allow=never',
  '-c',
  'protocol.https.allow=always',
  '-c',
  'protocol.ssh.allow=always',
  '-c',
  'protocol.ext.allow=never',
  '-c',
  'protocol.file.allow=never',
  '-c',
  'submodule.recurse=false',
  '--no-lazy-fetch',
];

/** A partial clone does not fetch a missing object from its promisor remote (`_GIT_SAFE_ENV`). */
export const GIT_SAFE_ENV: Readonly<Record<string, string>> = { GIT_NO_LAZY_FETCH: '1' };

/** Whether argv is one of the lookups verifyProject and the remote pass make, and nothing else. */
function isScrubLookup(argv: readonly string[]): boolean {
  const [tool, sub, ...rest] = argv;
  if (tool === 'git') {
    return (
      (sub === 'show' && rest.length === 1 && rest[0] === `HEAD:${MANIFEST_PATH}`) ||
      (sub === 'remote' && rest.length === 1 && rest[0] === '-v')
    );
  }
  if (tool !== 'gh' || sub !== 'api') return false;
  const slug = (rest[0] ?? '').match(/^repos\/([^/]+\/[^/]+)(\/contents\/.+)?$/);
  if (!slug || !isPlainSlug(slug[1] ?? '')) return false;
  if (slug[2] === `/contents/${MANIFEST_PATH}`) {
    return rest.length === 3 && rest[1] === '-H' && rest[2] === 'Accept: application/vnd.github.raw';
  }
  return (
    slug[2] === undefined &&
    rest.length === 3 &&
    rest[1] === '--jq' &&
    (rest[2] === '.visibility' || rest[2] === REPOSITORY_NAMES_JQ)
  );
}

/**
 * The runner the hook hands `$.process.run` to: it runs only the scrub's own lookups (reading the
 * manifest committed at HEAD, listing the remotes, two `gh api` reads of the tracker, and the
 * names GitHub gives a repository), and runs every `git` one with GIT_SAFE_OPTIONS and
 * GIT_SAFE_ENV. It passes on only the directory, the time limit and the environment. Anything
 * else rejects, which the lookup reads as a failure: no exemption. inspect_mods.py (the mod
 * doctor) vets only the exact call that hands it `$.process.run`, in this file.
 */
export function scrubLookupRunner(run: CommandRunner): CommandRunner {
  return async (argv, init) => {
    if (!isScrubLookup(argv)) {
      throw new Error(`public-surface-scrub: not a scrub lookup: ${argv.join(' ')}`);
    }
    const passed: { cwd?: string; env?: Record<string, string>; timeoutMs?: number } = {};
    if (init?.cwd !== undefined) passed.cwd = init.cwd;
    if (init?.timeoutMs !== undefined) passed.timeoutMs = init.timeoutMs;
    if (argv[0] !== 'git') {
      if (init?.env !== undefined) passed.env = init.env;
      return run(argv, passed);
    }
    passed.env = { ...(init?.env ?? {}), ...GIT_SAFE_ENV };
    return run(['git', ...GIT_SAFE_OPTIONS, ...argv.slice(1)], passed);
  };
}

/** The value cell of the `` | `key` | value | `` row of a manifest text, or undefined. */
export function manifestCell(text: string, key: string): string | undefined {
  for (const line of text.split(/\r?\n/)) {
    const cells = line
      .trim()
      .replace(/^\|+|\|+$/g, '')
      .split('|')
      .map((c) => c.trim());
    if (cells.length >= 2 && cells[0] === `\`${key}\``) {
      return cells[1];
    }
  }
  return undefined;
}

/**
 * The `owner/name` slugs of a cell that holds nothing else (backticked or not, comma or
 * whitespace separated); any other word, such as a TODO note or a placeholder, declares nothing.
 */
export function cellSlugs(cell: string | undefined): Set<string> {
  const tokens = (cell ?? '')
    .replace(/`/g, ' ')
    .toLowerCase()
    .split(/[\s,]+/)
    .filter(Boolean);
  return tokens.length > 0 && tokens.every((t) => MANIFEST_SLUG_RE.test(t)) ? new Set(tokens) : new Set();
}

/** The project as the tracker's committed manifest on GitHub confirms it. */
export interface VerifiedProject {
  tracker: string;
  /** `upstream_repo` of the tracker's GitHub manifest; empty when it names none. */
  githubUpstreams: Set<string>;
  /** `upstream_repo` of the manifest committed at HEAD of the checkout. */
  localUpstreams: Set<string>;
}

/**
 * Runs lookups under one wall-clock budget, starting at the first lookup, and keeps each
 * answer for the evaluation. A lookup that fails, exits non-zero, or runs out of time is null.
 */
export function createLookup(
  run: CommandRunner | undefined,
  budgetMs: number = LOOKUP_BUDGET_MS
): (argv: readonly string[], cwd?: string) => Promise<string | null> {
  let deadline: number | undefined;
  const answers = new Map<string, Promise<string | null>>();
  const once = async (argv: readonly string[], cwd?: string): Promise<string | null> => {
    if (!run) return null;
    deadline ??= Date.now() + budgetMs;
    const remaining = deadline - Date.now();
    if (remaining <= 0) return null;
    // The engine kills the child and rejects at timeoutMs; the timer also covers a runner that
    // ignores it, where the runtime has one.
    const timers = globalThis as {
      setTimeout?: (fn: () => void, ms: number) => unknown;
      clearTimeout?: (id: unknown) => void;
    };
    let timer: unknown;
    try {
      const ran = run(argv, { ...(cwd ? { cwd } : {}), timeoutMs: Math.ceil(remaining) });
      const result = timers.setTimeout
        ? await Promise.race([
            ran,
            new Promise<null>((resolve) => {
              timer = timers.setTimeout?.(() => resolve(null), remaining);
            }),
          ])
        : await ran;
      if (!result || result.exitCode !== 0 || typeof result.stdout !== 'string') return null;
      return result.stdout;
    } catch {
      return null;
    } finally {
      if (timer !== undefined) timers.clearTimeout?.(timer);
    }
  };
  return (argv, cwd) => {
    const key = JSON.stringify([cwd ?? '', ...argv]);
    let answer = answers.get(key);
    if (!answer) {
      answer = once(argv, cwd);
      answers.set(key, answer);
    }
    return answer;
  };
}

/**
 * The project's tracker and upstreams from sources the agent cannot write, or null.
 *
 * The same rule as `_is_private_destination` in
 * plugins/magpie-security/skills/issue-fix/guards/security_language.py: the tracker is the one
 * `tracker_repo` of the manifest committed at HEAD of the checkout (`git show`, never the working
 * tree), and the tracker's own manifest on GitHub's default branch must name itself
 * `tracker_repo`, and GitHub must report the tracker private (a public repository can name
 * itself the tracker too). Any failed lookup, or a manifest without exactly that, is null.
 */
export async function verifyProject(
  lookup: (argv: readonly string[], cwd?: string) => Promise<string | null>,
  dir: string | undefined
): Promise<VerifiedProject | null> {
  const local = await lookup(['git', 'show', `HEAD:${MANIFEST_PATH}`], dir);
  if (local === null) return null;
  const trackers = cellSlugs(manifestCell(local, 'tracker_repo'));
  if (trackers.size !== 1) return null;
  const [tracker] = [...trackers] as [string];
  const remote = await lookup([
    'gh',
    'api',
    `repos/${tracker}/contents/${MANIFEST_PATH}`,
    '-H',
    'Accept: application/vnd.github.raw',
  ]);
  if (remote === null) return null;
  const confirmed = cellSlugs(manifestCell(remote, 'tracker_repo'));
  if (confirmed.size !== 1 || !confirmed.has(tracker)) return null;
  // `visibility`, not `private`: an `internal` repository on GitHub Enterprise also reports
  // `private: true`, and is not private.
  const visibility = await lookup(['gh', 'api', `repos/${tracker}`, '--jq', '.visibility']);
  if (visibility?.trim() !== 'private') return null;
  return {
    tracker,
    githubUpstreams: cellSlugs(manifestCell(remote, 'upstream_repo')),
    localUpstreams: cellSlugs(manifestCell(local, 'upstream_repo')),
  };
}

/**
 * An upstream, or a fork of one: the same name under any owner (and, for an upstream on another
 * host, `host/owner/name`, under any host). A repository not written as a plain `owner/name`
 * (isPlainSlug) may be either, so it counts as one.
 */
export function isUpstreamOrFork(repo: string, upstreams: ReadonlySet<string>): boolean {
  if (!isPlainSlug(repo)) return true;
  const name = repo.split('/')[1];
  return [...upstreams].some((up) => up === repo || up.split('/').pop() === name);
}

/**
 * The names GitHub gives a repository, lower-cased: its own after any rename or transfer (GitHub
 * redirects the old name, and gh follows the redirect), and, for a fork, its parent's and its
 * source's. Null when the lookup fails or answers anything but those names.
 */
export async function githubRepositoryNames(
  lookup: (argv: readonly string[], cwd?: string) => Promise<string | null>,
  repo: string
): Promise<string[] | null> {
  const answer = await lookup(['gh', 'api', `repos/${repo}`, '--jq', REPOSITORY_NAMES_JQ]);
  if (answer === null) return null;
  let names: unknown;
  try {
    names = JSON.parse(answer);
  } catch {
    return null;
  }
  if (!Array.isArray(names) || names.length !== 3 || typeof names[0] !== 'string') return null;
  if (names.some((n) => n !== null && typeof n !== 'string')) return null;
  return names.filter((n): n is string => typeof n === 'string').map((n) => n.toLowerCase());
}

/**
 * The `owner/name` of a remote URL on github.com (`https://github.com/owner/name`,
 * `ssh://github.com/owner/name`, `git://github.com/owner/name`, `user@github.com:owner/name`, any
 * with `.git`), or undefined for anything else, such as a local path, whose repository the hook
 * cannot tell. A remote on another host, or behind an ssh host alias, is undefined too: the
 * lookups ask github.com, which may hold another repository of the same `owner/name`, the same
 * reason a gh target on another host is scanned (isPlainSlug).
 */
export function slugFromRemoteUrl(url: string): string | undefined {
  const match = url
    .trim()
    .toLowerCase()
    .match(/^(?:(?:https?|ssh|git):\/\/(?:[^@/\s]+@)?([^/\s]+)\/|[^@/\s]+@([^:/\s]+):)([^/\s]+\/[^/\s]+?)(?:\.git)?\/?$/);
  const host = (match?.[1] ?? match?.[2])?.replace(/:\d*$/, '');
  const slug = match?.[3];
  return host === 'github.com' && slug && isPlainSlug(slug) ? slug : undefined;
}

/**
 * Every repository `git remote -v` prints (fetch and push URLs, after `insteadOf`,
 * `pushInsteadOf` and `pushurl`), or null when a line is not a remote whose `owner/name` the
 * hook can read: then the directory's repository is unknown.
 */
export function remoteSlugsFromGit(output: string): string[] | null {
  const slugs: string[] = [];
  for (const line of output.split(/\r?\n/)) {
    if (!line.trim()) continue;
    // A partial clone's fetch line ends in its filter: `origin\t<url> (fetch) [blob:none]`.
    const url = line.match(/^\S+\t(\S+) \((?:fetch|push)\)(?: \[[^\]\s]+\])?$/)?.[1];
    const slug = url === undefined ? undefined : slugFromRemoteUrl(url);
    if (slug === undefined) return null;
    slugs.push(slug);
  }
  return slugs;
}

export interface ShellSubcommand {
  raw: string;
  separatorAfter?: string;
  subshellDepthDeltaBefore?: number;
  subshellDepthDeltaAfter?: number;
  hasUnclosedQuoteWithBinary?: boolean;
  // Inside a group that is piped or backgrounded (`{ cd x; true; } | cat`): it runs in a subshell.
  inPipedOrBackgroundGroup?: boolean;
}

/**
 * Helper to check if a string is completely enclosed in a matching pair of
 * outer parentheses (...) or braces {...}.
 */
function isEnclosedInMatchingGroup(str: string): boolean {
  const trimmed = str.trim();
  if (
    (!trimmed.startsWith('(') || !trimmed.endsWith(')')) &&
    (!trimmed.startsWith('{') || !trimmed.endsWith('}'))
  ) {
    return false;
  }
  const openChar = trimmed[0];
  const closeChar = openChar === '(' ? ')' : '}';
  let depth = 0;
  let inS = false;
  let inD = false;
  let isEsc = false;

  for (let i = 0; i < trimmed.length; i++) {
    const ch = trimmed[i];
    if (isEsc) {
      isEsc = false;
      continue;
    }
    if (ch === '\\' && !inS) {
      isEsc = true;
      continue;
    }
    if (ch === "'" && !inD) {
      inS = !inS;
      continue;
    }
    if (ch === '"' && !inS) {
      inD = !inD;
      continue;
    }
    if (!inS && !inD) {
      if (ch === openChar) {
        depth++;
      } else if (ch === closeChar) {
        depth--;
        if (depth === 0 && i < trimmed.length - 1) {
          return false;
        }
      }
    }
  }
  return depth === 0;
}

/**
 * Checks if a string has unbalanced parentheses or braces.
 */
function hasUnbalancedGroupDelimiters(str: string): boolean {
  let p = 0;
  let b = 0;
  let inS = false;
  let inD = false;
  let isEsc = false;

  for (let i = 0; i < str.length; i++) {
    const ch = str[i];
    if (isEsc) {
      isEsc = false;
      continue;
    }
    if (ch === '\\' && !inS) {
      isEsc = true;
      continue;
    }
    if (ch === "'" && !inD) {
      inS = !inS;
      continue;
    }
    if (ch === '"' && !inS) {
      inD = !inD;
      continue;
    }
    if (!inS && !inD) {
      if (ch === '(') p++;
      else if (ch === ')') {
        p--;
        if (p < 0) return true;
      } else if (ch === '{') b++;
      else if (ch === '}') {
        b--;
        if (b < 0) return true;
      }
    }
  }
  return p !== 0 || b !== 0;
}

/**
 * Splits a composite shell command line into individual subcommands along with
 * the trailing separator (&&, ;, \n, |, ||, &), respecting quoting rules and
 * subshell grouping parentheses and braces.
 */
export function splitShellSubcommands(commandLine: string): ShellSubcommand[] {
  const result: ShellSubcommand[] = [];
  if (!commandLine || typeof commandLine !== 'string') {
    return result;
  }

  let current = '';
  let inSingle = false;
  let inDouble = false;
  let isEscaped = false;
  let parenDepth = 0;
  let braceDepth = 0;
  const pendingHeredocs: { delim: string; stripTabs: boolean }[] = [];

  const pushCurrent = (sep?: string) => {
    const trimmed = current.trim();
    if (trimmed) {
      if (isEnclosedInMatchingGroup(trimmed)) {
        const isSubshell = trimmed.startsWith('(') && trimmed.endsWith(')');
        // Strip outer group delimiters and recursively split subcommands inside the group
        const inner = trimmed.slice(1, -1).trim();
        const innerSubs = splitShellSubcommands(inner);
        const firstInner = innerSubs[0];
        const lastInner = innerSubs[innerSubs.length - 1];
        if (firstInner && lastInner) {
          if (isSubshell) {
            firstInner.subshellDepthDeltaBefore = (firstInner.subshellDepthDeltaBefore || 0) + 1;
            lastInner.subshellDepthDeltaAfter = (lastInner.subshellDepthDeltaAfter || 0) + 1;
          }
          lastInner.separatorAfter = sep;
          if (sep === '|' || sep === '&') {
            for (const sub of innerSubs) sub.inPipedOrBackgroundGroup = true;
          }
          result.push(...innerSubs);
        }
      } else {
        result.push({ raw: trimmed, separatorAfter: sep });
      }
    }
    current = '';
  };

  for (let i = 0; i < commandLine.length; i++) {
    const char = commandLine[i];
    const next = commandLine[i + 1];

    if (isEscaped) {
      current += char;
      isEscaped = false;
      continue;
    }

    if (char === '\\' && !inSingle) {
      isEscaped = true;
      current += char;
      continue;
    }

    if (char === "'" && !inDouble) {
      inSingle = !inSingle;
      current += char;
      continue;
    }

    if (char === '"' && !inSingle) {
      inDouble = !inDouble;
      current += char;
      continue;
    }

    if (!inSingle && !inDouble) {
      // Check for heredoc operator << or <<- (excluding <<< herestring)
      if (char === '<' && next === '<' && commandLine[i + 2] !== '<') {
        let pos = i + 2;
        let stripTabs = false;
        if (commandLine[pos] === '-') {
          stripTabs = true;
          pos++;
        }
        while (pos < commandLine.length && (commandLine[pos] === ' ' || commandLine[pos] === '\t')) {
          pos++;
        }
        let delim = '';
        if (pos < commandLine.length) {
          const q = commandLine[pos];
          if (q === "'" || q === '"') {
            pos++;
            while (pos < commandLine.length && commandLine[pos] !== q) {
              delim += commandLine[pos];
              pos++;
            }
            if (pos < commandLine.length && commandLine[pos] === q) {
              pos++;
            }
          } else {
            while (
              pos < commandLine.length &&
              !/[\s;&|()<>]/.test(commandLine.charAt(pos))
            ) {
              delim += commandLine[pos];
              pos++;
            }
          }
        }
        if (delim) {
          if (delim.startsWith('\\')) {
            delim = delim.slice(1);
          }
          pendingHeredocs.push({ delim, stripTabs });
        }
        current += commandLine.slice(i, pos);
        i = pos - 1;
        continue;
      }

      if (char === '(') {
        parenDepth++;
        current += char;
        continue;
      }
      if (char === ')') {
        if (parenDepth > 0) parenDepth--;
        current += char;
        continue;
      }
      if (char === '{') {
        braceDepth++;
        current += char;
        continue;
      }
      if (char === '}') {
        if (braceDepth > 0) braceDepth--;
        current += char;
        continue;
      }

      // Only split on operators when NOT inside parentheses or braces
      if (parenDepth === 0 && braceDepth === 0) {
        if (char === '\n' || char === '\r') {
          // If there is a pending heredoc, consume its body line by line
          if (pendingHeredocs.length > 0) {
            current += char;
            if (char === '\r' && next === '\n') {
              current += next;
              i++;
            }
            while (pendingHeredocs.length > 0 && i + 1 < commandLine.length) {
              const target = pendingHeredocs[0];
              if (!target) break; // unreachable: the loop condition checked the length
              const lineStart = i + 1;
              let lineEnd = commandLine.indexOf('\n', lineStart);
              let hasCr = false;
              if (lineEnd === -1) {
                lineEnd = commandLine.length;
              } else if (lineEnd > lineStart && commandLine[lineEnd - 1] === '\r') {
                hasCr = true;
              }
              const rawLine = commandLine.slice(lineStart, hasCr ? lineEnd - 1 : lineEnd);
              const checkLine = target.stripTabs ? rawLine.replace(/^\t+/, '') : rawLine.trim();

              current += commandLine.slice(lineStart, lineEnd === commandLine.length ? lineEnd : lineEnd + 1);
              i = lineEnd === commandLine.length ? lineEnd - 1 : lineEnd;

              if (checkLine === target.delim) {
                pendingHeredocs.shift();
              }
            }
            pushCurrent('\n');
            continue;
          }

          pushCurrent('\n');
          continue;
        }
        if (char === ';') {
          pushCurrent(';');
          continue;
        }
        if (char === '&') {
          if (next === '&') {
            pushCurrent('&&');
            i++; // skip second &
            continue;
          }
          // Single & is background separator unless part of >& redirection
          const prev = i > 0 ? commandLine[i - 1] : '';
          if (prev !== '>') {
            pushCurrent('&');
            continue;
          }
        }
        if (char === '|' && next === '|') {
          pushCurrent('||');
          i++; // skip second |
          continue;
        }
        if (char === '|') {
          pushCurrent('|');
          continue;
        }
      }
    }

    current += char;
  }

  pushCurrent(undefined);

  // Fail closed if a quote is still open at the end and commandLine contains git or gh
  if ((inSingle || inDouble) && /\b(?:git|gh)\b/i.test(commandLine)) {
    const lastSub = result[result.length - 1];
    if (lastSub) {
      lastSub.hasUnclosedQuoteWithBinary = true;
    } else {
      result.push({ raw: commandLine, hasUnclosedQuoteWithBinary: true });
    }
  }

  return result;
}

/**
 * Splits a composite shell command line into individual subcommand strings.
 */
export function splitShellCommands(commandLine: string): string[] {
  return splitShellSubcommands(commandLine).map((s) => s.raw);
}

/**
 * Tokenizes a single subcommand line into an argv array according to POSIX shell
 * quoting and escaping rules.
 */
export function tokenizeShellWords(subcommand: string): string[] {
  const tokens: string[] = [];
  if (!subcommand || typeof subcommand !== 'string') {
    return tokens;
  }

  let current = '';
  let inSingle = false;
  let inDouble = false;
  let isEscaped = false;
  let hasToken = false;

  for (let i = 0; i < subcommand.length; i++) {
    const char = subcommand.charAt(i);

    if (isEscaped) {
      current += char;
      hasToken = true;
      isEscaped = false;
      continue;
    }

    if (char === '\\' && !inSingle) {
      if (inDouble) {
        const next = subcommand[i + 1];
        if (next === '"' || next === '\\' || next === '$' || next === '`' || next === '\n') {
          isEscaped = true;
          continue;
        }
        current += char;
        hasToken = true;
      } else {
        isEscaped = true;
      }
      continue;
    }

    if (char === "'" && !inDouble) {
      inSingle = !inSingle;
      hasToken = true;
      continue;
    }

    if (char === '"' && !inSingle) {
      inDouble = !inDouble;
      hasToken = true;
      continue;
    }

    if (/\s/.test(char) && !inSingle && !inDouble) {
      if (hasToken || current.length > 0) {
        tokens.push(current);
        current = '';
        hasToken = false;
      }
      continue;
    }

    current += char;
    hasToken = true;
  }

  if (hasToken || current.length > 0) {
    tokens.push(current);
  }

  return tokens;
}

/**
 * Normalizes path segments (collapsing . and ..) without requiring node:path.
 */
export function normalizePathSegments(p: string): string {
  if (!p) return '';
  const isAbsSlash = p.startsWith('/') || p.startsWith('\\');
  const driveMatch = p.match(/^([a-zA-Z]:)[\\/]/);
  const prefix = driveMatch ? `${driveMatch[1]}/` : isAbsSlash ? '/' : '';
  const rest = driveMatch ? p.slice(driveMatch[0].length) : isAbsSlash ? p.slice(1) : p;

  const parts = rest.split(/[\\/]+/);
  const stack: string[] = [];
  for (const part of parts) {
    if (!part || part === '.') continue;
    if (part === '..') {
      if (stack.length > 0 && stack[stack.length - 1] !== '..') {
        stack.pop();
      } else if (!prefix) {
        stack.push('..');
      }
    } else {
      stack.push(part);
    }
  }
  return prefix + stack.join('/');
}

/**
 * Resolves a file path relative to an optional directory without requiring node:path.
 */
export function resolvePath(dir: string | undefined, filePath: string): string {
  if (!filePath) return '';
  const trimmed = filePath.trim().replace(/^['"]|['"]$/g, '');
  if (!dir || trimmed.startsWith('/') || trimmed.startsWith('\\') || /^[a-zA-Z]:/.test(trimmed)) {
    return normalizePathSegments(trimmed);
  }
  const cleanDir = dir.trim().replace(/[\\/]+$/, '');
  const cleanPath = trimmed.replace(/^\.[\\/]+/, '').replace(/^[\\/]+/, '');
  return normalizePathSegments(`${cleanDir}/${cleanPath}`);
}

export interface ParsedSubcommand {
  raw: string;
  isPublicSurfaceCommand: boolean;
  commandType: string;
  targetRepo?: string;
  gitCwd?: string;
  cdDir?: string;
  extractedTexts: string[];
  referencedFiles: string[];
  redirectedFiles: string[];
  hasDynamicInput: boolean;
  isGraphqlMutation?: boolean;
  isLiteralUnknownEndpoint?: boolean;
  /** For `gh api`: the REST endpoint path, with any host, `v3` prefix and query string stripped. */
  apiEndpoint?: string;
  /** For `gh api`: the HTTP method given with `-X` / `--method`, upper-cased. */
  apiMethod?: string;
  hasGitDirOrWorkTree?: boolean;
  /** The command runs with environment set for it: a leading `NAME=value` or an `env` wrapper, after any prefix. */
  setsOwnEnvironment?: boolean;
  /** A `gh` command with its own GH_HOST / GH_CONFIG_DIR / enterprise token / HOME / XDG_CONFIG_HOME. */
  setsGhContext?: boolean;
  /** A gh command the hook reads exactly as gh will (see readGhTarget); only its target is trusted. */
  ghSimple?: boolean;
  /** Words that may name a file: read and scanned when they do, ignored when they do not. */
  optionalFiles?: string[];
}

/**
 * Detects dynamic shell constructs that cannot be statically inspected:
 * command substitution ($(...) or `...`), parameter expansion ($VAR or ${VAR}),
 * process substitution (<(...)), and heredocs (<<).
 * Correctly ignores literal $VAR inside single quotes (e.g. -m 'costs $HOME').
 */
export function hasDynamicShellConstructs(subcommand: string): boolean {
  let inSingle = false;
  let inDouble = false;
  let isEscaped = false;

  for (let i = 0; i < subcommand.length; i++) {
    const char = subcommand[i];
    if (isEscaped) {
      isEscaped = false;
      continue;
    }
    if (char === '\\' && !inSingle) {
      isEscaped = true;
      continue;
    }
    if (char === "'" && !inDouble) {
      inSingle = !inSingle;
      continue;
    }
    if (char === '"' && !inSingle) {
      inDouble = !inDouble;
      continue;
    }
    if (!inSingle) {
      if (char === '`') return true;
      if (char === '$' && i + 1 < subcommand.length) {
        const next = subcommand.charAt(i + 1);
        if (next === '(' || next === '{' || /[a-zA-Z_]/.test(next)) {
          return true;
        }
      }
      if (!inDouble) {
        if (char === '<' && i + 1 < subcommand.length) {
          const next = subcommand[i + 1];
          if (next === '<' || next === '(') {
            return true;
          }
        }
      }
    }
  }
  return false;
}

/**
 * Extracts a target repository slug from positional PR or issue URLs:
 * https://github.com/<owner>/<repo>/pull/<id> or /issues/<id>
 * Ignores URLs that appear inside flag values or body arguments.
 */
/**
 * `gh` flags whose arity is the same in every gh command, the only ones a *simple* command may
 * carry besides its one repository flag (see readGhTarget). Short flags that mean different
 * things in different commands (`-a`, `-c`, `-d`, `-e`, `-l`, `-m`, `-p`, `-r`, `-s`, `-w`, ...)
 * are in neither set, so any of them makes the command not simple, and it is scanned.
 */
const GH_VALUE_FLAGS_EVERYWHERE: ReadonlySet<string> = new Set([
  '-t', '--title', '-b', '--body', '-F', '--body-file', '-B', '--base', '-H', '--head',
  '-T', '--template', '--assignee', '--reviewer', '--milestone', '--project', '--label',
  '--add-label', '--remove-label', '--add-assignee', '--remove-assignee', '--add-reviewer',
  '--remove-reviewer', '--add-project', '--remove-project', '--field', '--raw-field', '-X',
  '--method', '--header', '--input', '--jq', '--notes', '--notes-file',
]);

/** `gh` flags that take no value in every gh command. */
const GH_BOOL_FLAGS_EVERYWHERE: ReadonlySet<string> = new Set([
  '--draft', '--web', '--editor', '--fill', '--fill-first', '--fill-verbose',
  '--dry-run', '--no-maintainer-edit', '--yes', '--approve', '--request-changes',
]);

/** Groups whose verb must be known for the command to be read; otherwise it is scanned whole. */
const GH_VERB_GROUPS: ReadonlySet<string> = new Set(['pr', 'issue', 'release', 'gist', 'repo']);

/** Characters that let the shell rewrite a word: no simple command has one outside quotes. */
const GH_UNSIMPLE_CHARS = /[$`{}*?[]/;

/**
 * The parts of a command line the shell may still rewrite: everything outside quotes, plus `$`
 * and backticks inside double quotes (where they still expand). Single-quoted text is literal and
 * dropped; so is the rest of double-quoted text. A `$` right before a quote (`$'...'`, `$"..."`)
 * is outside the quotes and so stays in, and disqualifies.
 */
export function shellActiveText(command: string): string {
  let out = '';
  let quote: string | undefined;
  for (let i = 0; i < command.length; i++) {
    const c = command[i] ?? '';
    if (quote === "'") {
      if (c === "'") quote = undefined;
    } else if (quote === '"') {
      if (c === '\\') {
        i++;
      } else if (c === '"') {
        quote = undefined;
      } else if (c === '$' || c === '`') {
        out += c;
      }
    } else if (c === "'" || c === '"') {
      quote = c;
    } else {
      out += c;
    }
  }
  return out;
}

/**
 * The repository a gh command targets and whether the command is *simple*: one the hook can read
 * exactly as gh will, so its target may exempt it (the tracker) or let it pass (an unrelated
 * repository). Anything else is scanned, which blocks only when a forbidden term is present.
 * Simple means, with the repository flags already moved after the verb (hoistGhRepositoryFlags):
 *   - the group and verb are known, and nothing but repository flags preceded the verb;
 *   - no `--`, and none of `$ ` { } * ? [` where the shell can still act on it: outside quotes,
 *     or `$` / backtick inside double quotes (shellActiveText);
 *   - at most one `-R` / `--repo`, and every other flag has the same arity in every gh command
 *     (GH_VALUE_FLAGS_EVERYWHERE, GH_BOOL_FLAGS_EVERYWHERE), long `--flag=value` included; any
 *     other single-dash token longer than two characters (grouped short flags) disqualifies;
 *   - no positional holding `/` together with a repository flag, and without one only a single
 *     exact github.com pull/issue URL (any other host, path, `owner/repo#7` or `owner/repo`
 *     disqualifies); `gh api` excepted, its endpoint is read by the api parser.
 * The value of a value-taking flag is skipped, so `--body "-Rx/y"` is text.
 */
export function readGhTarget(
  tokens: string[],
  ghIdx: number,
  command: string
): { repo?: string; simple: boolean; verbKnown: boolean } {
  const group = tokens[ghIdx + 1] ?? '';
  const verb = tokens[ghIdx + 2] ?? '';
  const verbKnown = group !== '' && !group.startsWith('-') && (group === 'api' || (verb !== '' && !verb.startsWith('-')));
  let simple = verbKnown && !GH_UNSIMPLE_CHARS.test(shellActiveText(command)) && !tokens.includes('--');
  const repos: string[] = [];
  let urlRepo: string | undefined;
  let sawSlashPositional = false;
  let urlCount = 0;
  let otherSlashPositional = false;
  for (let i = ghIdx + (group === 'api' ? 2 : 3); i < tokens.length; i++) {
    const token = tokens[i] ?? '';
    if (token === '--') break;
    if ((token === '-R' || token === '--repo') && i + 1 < tokens.length) {
      repos.push((tokens[i + 1] ?? '').toLowerCase());
      i++;
      continue;
    }
    if (token.startsWith('--repo=')) {
      repos.push(token.slice('--repo='.length).toLowerCase());
      continue;
    }
    if (token.startsWith('-R') && token.length > 2) {
      repos.push(token.slice(token.startsWith('-R=') ? 3 : 2).toLowerCase());
      continue;
    }
    if (token.startsWith('--')) {
      const name = token.split('=', 1)[0] ?? token;
      if (token.includes('=')) {
        if (!GH_VALUE_FLAGS_EVERYWHERE.has(name)) simple = false;
      } else if (GH_VALUE_FLAGS_EVERYWHERE.has(token)) {
        i++;
      } else if (!GH_BOOL_FLAGS_EVERYWHERE.has(token)) {
        simple = false;
      }
      continue;
    }
    if (token.startsWith('-') && token.length > 1) {
      if (token.length > 2) {
        simple = false;
      } else if (GH_VALUE_FLAGS_EVERYWHERE.has(token)) {
        i++;
      } else if (!GH_BOOL_FLAGS_EVERYWHERE.has(token)) {
        simple = false;
      }
      continue;
    }
    if (token.includes('/')) sawSlashPositional = true;
    const url = token.match(/^https?:\/\/github\.com\/([a-z0-9_.-]+\/[a-z0-9_.-]+)\/(?:pull|issues)\/\d+$/i)?.[1];
    if (url) {
      urlCount++;
      urlRepo = urlRepo ?? url.toLowerCase();
    } else if (token.includes('/')) {
      otherSlashPositional = true;
    }
  }
  // A positional holding `/` is a selector gh may resolve to another repository. With a
  // repository flag, any such positional makes the target uncertain. Without one, only a single
  // exact `https://github.com/<owner>/<repo>/(pull|issues)/<n>` URL names the target; any other
  // slash positional (another host, a trailing path, `owner/repo#7`, `owner/repo`) or a second URL
  // does not. gh api's endpoint is its own selector and is read by the api parser instead.
  if (repos.length > 1) simple = false;
  if (group !== 'api') {
    if (repos.length > 0 && sawSlashPositional) simple = false;
    if (otherSlashPositional || urlCount > 1) simple = false;
  }
  return { repo: repos[0] ?? urlRepo, simple, verbKnown };
}

/** Variables that change where, or as whom, gh posts. */
const GH_CONTEXT_ENV_VARS: ReadonlyArray<string> = [
  'GH_HOST',
  'GH_CONFIG_DIR',
  'GH_ENTERPRISE_TOKEN',
  'GITHUB_ENTERPRISE_TOKEN',
  'HOME',
  'XDG_CONFIG_HOME',
];

/**
 * Moves the repository flags given before the command group, or between the group and the
 * subcommand, to just after the subcommand: `gh -R x pr -R y create ...` becomes
 * `gh pr create -R x -R y ...`. Anything else is left as written.
 */
export function hoistGhRepositoryFlags(tokens: string[], ghIdx: number): string[] {
  const moved: string[] = [];
  const rest: string[] = [];
  let k = ghIdx + 1;
  const takeRepoFlags = () => {
    while (k < tokens.length) {
      const t = tokens[k] ?? '';
      if ((t === '-R' || t === '--repo') && k + 1 < tokens.length) {
        moved.push(t, tokens[k + 1] ?? '');
        k += 2;
      } else if (t.startsWith('--repo=') || (t.startsWith('-R') && t.length > 2)) {
        moved.push(t);
        k += 1;
      } else {
        return;
      }
    }
  };
  takeRepoFlags();
  const group = tokens[k];
  if (group === undefined || group.startsWith('-')) return tokens;
  rest.push(group);
  k += 1;
  takeRepoFlags();
  const sub = tokens[k];
  if (moved.length === 0) return tokens;
  if (sub === undefined || sub.startsWith('-')) {
    return [...tokens.slice(0, ghIdx + 1), ...rest, ...moved, ...tokens.slice(k)];
  }
  return [...tokens.slice(0, ghIdx + 1), ...rest, sub, ...moved, ...tokens.slice(k + 1)];
}

/**
 * Whether the shell would brace-expand part of this command: an unquoted `{...}` holding an
 * unquoted `,` or `..` (`{a,b}`, `{1..3}`). Quoted braces are literal text.
 */
export function hasUnquotedBraceExpansion(command: string): boolean {
  let quote: string | undefined;
  let depth = 0;
  let expands = false;
  for (let i = 0; i < command.length; i++) {
    const c = command[i];
    if (quote) {
      if (c === '\\' && quote === '"') i++;
      else if (c === quote) quote = undefined;
      continue;
    }
    if (c === '\\') {
      i++;
    } else if (c === "'" || c === '"') {
      quote = c;
    } else if (c === '{') {
      depth++;
    } else if (c === '}' && depth > 0) {
      depth--;
      if (expands) return true;
    } else if (depth > 0 && (c === ',' || (c === '.' && command[i + 1] === '.'))) {
      expands = true;
    }
  }
  return false;
}

/**
 * Checks if tokens array contains an explicit message or file flag.
 * Handles -m, -F, --message, --file, and clustered short flags like -am, -sam.
 */
export function hasMessageOrFileFlag(tokens: string[]): boolean {
  return tokens.some((t) =>
    t === '-m' ||
    t === '-F' ||
    t.startsWith('--message') ||
    t.startsWith('--file') ||
    (t.startsWith('-') && !t.startsWith('--') && (t.includes('m') || t.includes('F')))
  );
}

/**
 * Parses message and file options (-m, -F, --message, --file, clustered -am)
 * for git commit, git tag, git merge.
 * Returns the updated index i.
 */
export function parseMessageAndFileFlags(
  tokens: string[],
  i: number,
  result: ParsedSubcommand
): number {
  const token = tokens[i];
  // No token at i means nothing to parse; callers only pass an index inside tokens.
  if (token === undefined) return i;
  // The flag's value, when there is a next token; `undefined` stands for `i + 1 >= tokens.length`.
  const nextToken = tokens[i + 1];

  // -F <file>, -F<file>, --file <file>, --file=<file>
  if (token === '-F' || token === '--file') {
    if (nextToken !== undefined) {
      const file = nextToken;
      if (file === '-') {
        result.hasDynamicInput = true;
      } else {
        result.referencedFiles.push(file);
      }
      return i + 1;
    }
    return i;
  }
  if (token.startsWith('--file=')) {
    const file = token.slice('--file='.length);
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i;
  }
  if (token.startsWith('-F') && token.length > 2) {
    const file = token.slice(2);
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i;
  }

  // -m <msg>, -m<msg>, --message <msg>, --message=<msg>
  if (token === '-m' || token === '--message') {
    if (nextToken !== undefined) {
      result.extractedTexts.push(nextToken);
      return i + 1;
    }
    return i;
  }
  if (token.startsWith('--message=')) {
    result.extractedTexts.push(token.slice('--message='.length));
    return i;
  }
  if (token.startsWith('-m') && token.length > 2) {
    result.extractedTexts.push(token.slice(2));
    return i;
  }

  // Clustered short flags ending in m or F: e.g. -am"msg", -am msg, -sam msg
  if (token.startsWith('-') && !token.startsWith('--') && (token.includes('m') || token.includes('F'))) {
    const mIdx = token.indexOf('m');
    const fIdx = token.indexOf('F');
    if (mIdx !== -1) {
      if (mIdx < token.length - 1) {
        result.extractedTexts.push(token.slice(mIdx + 1));
      } else if (nextToken !== undefined) {
        result.extractedTexts.push(nextToken);
        return i + 1;
      }
    } else if (fIdx !== -1) {
      if (fIdx < token.length - 1) {
        const file = token.slice(fIdx + 1);
        if (file === '-') {
          result.hasDynamicInput = true;
        } else {
          result.referencedFiles.push(file);
        }
      } else if (nextToken !== undefined) {
        const file = nextToken;
        if (file === '-') {
          result.hasDynamicInput = true;
        } else {
          result.referencedFiles.push(file);
        }
        return i + 1;
      }
    }
    return i;
  }

  return i;
}

/**
 * Parses body and body-file options (-b, --body, -F, --body-file)
 * for gh commands (pr create/edit/review/comment/merge, issue create/edit/comment).
 * Returns the updated index i.
 */
export function parseBodyFlags(
  tokens: string[],
  i: number,
  result: ParsedSubcommand,
  bodyFileFlag: string = '--body-file'
): number {
  const token = tokens[i];
  // No token at i means nothing to parse; callers only pass an index inside tokens.
  if (token === undefined) return i;
  // The flag's value, when there is a next token; `undefined` stands for `i + 1 >= tokens.length`.
  const nextToken = tokens[i + 1];

  if ((token === '-b' || token === '--body') && nextToken !== undefined) {
    result.extractedTexts.push(nextToken);
    return i + 1;
  }
  if (token.startsWith('-b') && token.length > 2) {
    result.extractedTexts.push(token.slice(2));
    return i;
  }
  if (token.startsWith('--body=')) {
    result.extractedTexts.push(token.slice('--body='.length));
    return i;
  }
  if ((token === '-F' || token === bodyFileFlag) && nextToken !== undefined) {
    const file = nextToken;
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i + 1;
  }
  if (token.startsWith('-F') && token.length > 2) {
    const file = token.slice(2);
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i;
  }
  if (token.startsWith(`${bodyFileFlag}=`)) {
    const file = token.slice(`${bodyFileFlag}=`.length);
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i;
  }

  return i;
}

/**
 * Parses title options (-t, --title) for gh commands.
 * Returns the updated index i.
 */
export function parseTitleFlags(
  tokens: string[],
  i: number,
  result: ParsedSubcommand
): number {
  const token = tokens[i];
  // No token at i means nothing to parse; callers only pass an index inside tokens.
  if (token === undefined) return i;
  // The flag's value, when there is a next token; `undefined` stands for `i + 1 >= tokens.length`.
  const nextToken = tokens[i + 1];
  if ((token === '-t' || token === '--title') && nextToken !== undefined) {
    result.extractedTexts.push(nextToken);
    return i + 1;
  }
  if (token.startsWith('-t') && token.length > 2) {
    result.extractedTexts.push(token.slice(2));
    return i;
  }
  if (token.startsWith('--title=')) {
    result.extractedTexts.push(token.slice('--title='.length));
    return i;
  }
  return i;
}

/**
 * Parses comment options (-c, --comment) for gh pr/issue close commands.
 * Returns the updated index i.
 */
export function parseCommentFlags(
  tokens: string[],
  i: number,
  result: ParsedSubcommand
): number {
  const token = tokens[i];
  // No token at i means nothing to parse; callers only pass an index inside tokens.
  if (token === undefined) return i;
  // The flag's value, when there is a next token; `undefined` stands for `i + 1 >= tokens.length`.
  const nextToken = tokens[i + 1];
  if ((token === '-c' || token === '--comment') && nextToken !== undefined) {
    result.extractedTexts.push(nextToken);
    return i + 1;
  }
  if (token.startsWith('-c') && token.length > 2) {
    result.extractedTexts.push(token.slice(2));
    return i;
  }
  if (token.startsWith('--comment=')) {
    result.extractedTexts.push(token.slice('--comment='.length));
    return i;
  }
  return i;
}

/**
 * Parses release notes options (-n, --notes, -F, --notes-file) for gh release create.
 * Returns the updated index i.
 */
export function parseReleaseNotesFlags(
  tokens: string[],
  i: number,
  result: ParsedSubcommand
): number {
  const token = tokens[i];
  // No token at i means nothing to parse; callers only pass an index inside tokens.
  if (token === undefined) return i;
  // The flag's value, when there is a next token; `undefined` stands for `i + 1 >= tokens.length`.
  const nextToken = tokens[i + 1];
  if ((token === '-n' || token === '--notes') && nextToken !== undefined) {
    result.extractedTexts.push(nextToken);
    return i + 1;
  }
  if (token.startsWith('-n') && token.length > 2) {
    result.extractedTexts.push(token.slice(2));
    return i;
  }
  if (token.startsWith('--notes=')) {
    result.extractedTexts.push(token.slice('--notes='.length));
    return i;
  }
  if ((token === '-F' || token === '--notes-file') && nextToken !== undefined) {
    const file = nextToken;
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i + 1;
  }
  if (token.startsWith('-F') && token.length > 2) {
    const file = token.slice(2);
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i;
  }
  if (token.startsWith('--notes-file=')) {
    const file = token.slice('--notes-file='.length);
    if (file === '-') {
      result.hasDynamicInput = true;
    } else {
      result.referencedFiles.push(file);
    }
    return i;
  }
  return i;
}

export function parseSubcommand(subcommand: string): ParsedSubcommand {
  const result: ParsedSubcommand = {
    raw: subcommand,
    isPublicSurfaceCommand: false,
    commandType: '',
    extractedTexts: [],
    referencedFiles: [],
    redirectedFiles: [],
    hasDynamicInput: false,
  };

  let trimmed = subcommand.trim();
  if (!trimmed) {
    return result;
  }

  // Strip subshell parentheses: ( cmd ) or (( cmd ))
  while (trimmed.startsWith('(') && trimmed.endsWith(')')) {
    trimmed = trimmed.slice(1, -1).trim();
  }
  while (trimmed.startsWith('{') && trimmed.endsWith('}')) {
    trimmed = trimmed.slice(1, -1).trim();
  }
  if (!trimmed) {
    return result;
  }

  // Fail closed if group delimiters are unbalanced (opens a group it does not close, or closes without open)
  if (hasUnbalancedGroupDelimiters(trimmed)) {
    result.isPublicSurfaceCommand = true;
    result.hasDynamicInput = true;
    result.commandType = 'unresolvable subshell';
    return result;
  }

  if (hasDynamicShellConstructs(trimmed)) {
    result.hasDynamicInput = true;
  }

  const rawTokens = tokenizeShellWords(trimmed);
  if (rawTokens.length === 0) {
    return result;
  }

  // Detect file redirection operators in subcommand (> or >>)
  for (let i = 0; i < rawTokens.length; i++) {
    const t = rawTokens[i];
    if (t === undefined) break; // unreachable: i < rawTokens.length
    const redirectTarget = rawTokens[i + 1];
    if ((t === '>' || t === '>>' || t === '1>' || t === '1>>') && redirectTarget !== undefined) {
      result.redirectedFiles.push(redirectTarget);
      i++;
    } else if (t.startsWith('>') || t.startsWith('>>') || t.startsWith('1>') || t.startsWith('1>>')) {
      const target = t.replace(/^(?:1?>{1,2})/, '');
      if (target) {
        result.redirectedFiles.push(target);
      }
    }
  }

  // Transparent shell control prefixes that precede command invocations
  const TRANSPARENT_SHELL_PREFIXES = new Set([
    'then',
    'do',
    'else',
    'elif',
    '!',
    'if',
    'while',
    'until',
    '{',
    '}',
    'builtin',
  ]);

  // Unwrap common command wrappers (command, env) and environment variable assignments
  let tokens = rawTokens;
  const leadingEnv: Record<string, string> = {};
  let cmdIdx = 0;
  while (cmdIdx < tokens.length) {
    const t = tokens[cmdIdx];
    if (t === undefined) break; // unreachable: cmdIdx < tokens.length
    if (TRANSPARENT_SHELL_PREFIXES.has(t)) {
      cmdIdx++;
    } else if (t === 'command') {
      cmdIdx++;
      if (cmdIdx < tokens.length && tokens[cmdIdx] === '-p') {
        cmdIdx++;
      }
    } else if (t === 'env') {
      result.setsOwnEnvironment = true;
      cmdIdx++;
      while (cmdIdx < tokens.length) {
        const envTok = tokens[cmdIdx];
        if (envTok === undefined || !envTok.startsWith('-')) break;
        const envArg = tokens[cmdIdx + 1];
        if ((envTok === '-C' || envTok === '--chdir') && envArg !== undefined) {
          result.gitCwd = result.gitCwd ? resolvePath(result.gitCwd, envArg) : envArg;
          cmdIdx += 2;
        } else if (envTok.startsWith('--chdir=')) {
          const dir = envTok.slice('--chdir='.length);
          result.gitCwd = result.gitCwd ? resolvePath(result.gitCwd, dir) : dir;
          cmdIdx++;
        } else if (envTok.startsWith('-C') && envTok.length > 2) {
          const dir = envTok.slice(2);
          result.gitCwd = result.gitCwd ? resolvePath(result.gitCwd, dir) : dir;
          cmdIdx++;
        } else if (envTok === '-u' && envArg !== undefined) {
          cmdIdx += 2;
        } else {
          cmdIdx++;
        }
      }
    } else if (/^[a-zA-Z_][a-zA-Z0-9_]*=/.test(t)) {
      const eq = t.indexOf('=');
      leadingEnv[t.slice(0, eq)] = t.slice(eq + 1);
      result.setsOwnEnvironment = true;
      cmdIdx++;
    } else {
      break;
    }
  }

  tokens = tokens.slice(cmdIdx);
  cmdIdx = 0;

  const firstToken = tokens[0];
  if (firstToken === undefined) {
    return result;
  }

  const getCommandBasename = (cmd: string): string => {
    return cmd.split(/[/\\]/).pop()?.toLowerCase().replace(/\.exe$/, '') ?? cmd.toLowerCase();
  };

  const binary = getCommandBasename(firstToken);

  // Check for eval and sh/bash/zsh -c executing git or gh
  if (binary === 'eval') {
    const evalStr = tokens.slice(1).join(' ');
    if (/\b(?:git|gh)\b/i.test(evalStr)) {
      result.isPublicSurfaceCommand = true;
      result.hasDynamicInput = true;
      result.commandType = 'eval (invoking git/gh)';
      return result;
    }
  }

  if (binary === 'sh' || binary === 'bash' || binary === 'zsh') {
    const cIndex = tokens.findIndex((tok, idx) => idx > 0 && /-[a-zA-Z]*c/.test(tok));
    if (cIndex !== -1) {
      const cmdStr = tokens.slice(cIndex + 1).join(' ');
      if (/\b(?:git|gh)\b/i.test(cmdStr)) {
        result.isPublicSurfaceCommand = true;
        result.hasDynamicInput = true;
        result.commandType = `${binary} -c (invoking git/gh)`;
        return result;
      }
    }
  }

  // Known command wrappers that might invoke git or gh
  const KNOWN_WRAPPERS = new Set([
    'sudo',
    'nohup',
    'time',
    'nice',
    'timeout',
    'exec',
    'xargs',
    'builtin',
    'strace',
    'ltrace',
    'watch',
    'setsid',
  ]);

  // If binary is neither 'git' nor 'gh' nor 'cd':
  // If it's a known wrapper, check if git or gh appears in command position after wrapper options or arguments.
  // Otherwise, ignore git/gh plain arguments (e.g. grep git notes.md, which gh, brew upgrade gh).
  if (binary !== 'git' && binary !== 'gh' && binary !== 'cd' && binary !== 'pushd') {
    if (KNOWN_WRAPPERS.has(binary)) {
      for (let i = 1; i < tokens.length; i++) {
        const wrappedToken = tokens[i];
        if (wrappedToken === undefined) break; // unreachable: i < tokens.length
        const innerCmd = getCommandBasename(wrappedToken);
        if (innerCmd === 'git' || innerCmd === 'gh') {
          result.isPublicSurfaceCommand = true;
          result.hasDynamicInput = true;
          result.commandType = `wrapped command (${binary} ${innerCmd})`;
          return result;
        }
      }
    }
    return result;
  }

  // Check GH_REPO= environment variable: only apply to gh commands, NOT git, and NOT gh api!
  if (leadingEnv['GH_REPO'] && binary === 'gh') {
    const sub1 = tokens.length > 1 ? tokens[1] : '';
    if (sub1 !== 'api') {
      result.targetRepo = leadingEnv['GH_REPO'].toLowerCase();
    }
  }

  // Handle cd and pushd commands for tracking directory state
  if ((binary === 'cd' || binary === 'pushd') && cmdIdx + 1 < tokens.length) {
    result.cdDir = tokens[cmdIdx + 1];
    return result;
  }

  // Find git binary in tokens
  if (binary === 'git') {
    if (leadingEnv['GIT_DIR'] || leadingEnv['GIT_WORK_TREE']) {
      result.hasGitDirOrWorkTree = true;
    }

    let subcmdIndex = -1;
    let gitCwd: string | undefined = result.gitCwd;

    // Parse git global options before the git subcommand
    for (let i = cmdIdx + 1; i < tokens.length; i++) {
      const token = tokens[i];
      if (token === undefined) break; // unreachable: i < tokens.length

      // -C <dir> or -C=<dir> (case-sensitive; repeated -Cs compose!)
      const cDirArg = tokens[i + 1];
      if (token === '-C' && cDirArg !== undefined) {
        gitCwd = gitCwd ? resolvePath(gitCwd, cDirArg) : cDirArg;
        i++; // skip directory argument
        continue;
      }
      if (token.startsWith('-C=')) {
        const nextDir = token.slice(3);
        gitCwd = gitCwd ? resolvePath(gitCwd, nextDir) : nextDir;
        continue;
      }

      // --git-dir <path>, --git-dir=<path>, --work-tree <path>, --work-tree=<path>
      if (token === '--git-dir' || token === '--work-tree') {
        result.hasGitDirOrWorkTree = true;
        if (i + 1 < tokens.length) {
          i++; // skip path argument
        }
        continue;
      }
      if (token.startsWith('--git-dir=') || token.startsWith('--work-tree=')) {
        result.hasGitDirOrWorkTree = true;
        continue;
      }

      // Skip options that take an argument: -c <name>=<val>, --config-env <name>=<envvar>, etc.
      if (token === '-c' || token === '--config-env') {
        i++; // skip config value
        continue;
      }

      // Skip other flags
      if (token.startsWith('-')) {
        continue;
      }

      // First non-flag token is git subcommand
      subcmdIndex = i;
      break;
    }

    if (gitCwd) {
      result.gitCwd = gitCwd;
    }

    if (subcmdIndex === -1) {
      return result;
    }

    const subcmd = tokens[subcmdIndex];

    // 1. git commit
    if (subcmd === 'commit') {
      result.isPublicSurfaceCommand = true;
      result.commandType = result.hasGitDirOrWorkTree ? 'git commit (with --git-dir/GIT_DIR)' : 'git commit';

      for (let i = subcmdIndex + 1; i < tokens.length; i++) {
        const token = tokens[i];
        if (token === undefined) break; // unreachable: i < tokens.length

        // Message reuse options: dynamically reuse text from history -> flag as dynamic input (fail closed)
        if (
          token === '-C' ||
          token === '-c' ||
          /^-[Cc].+/.test(token) ||
          token === '--reuse-message' ||
          token.startsWith('--reuse-message=') ||
          token === '--reedit-message' ||
          token.startsWith('--reedit-message=') ||
          token === '--fixup' ||
          token.startsWith('--fixup=') ||
          token === '--squash' ||
          token.startsWith('--squash=')
        ) {
          result.hasDynamicInput = true;
          const reuseArg = tokens[i + 1];
          if (
            (token === '-C' || token === '-c' || token === '--reuse-message' || token === '--reedit-message' || token === '--fixup' || token === '--squash') &&
            reuseArg !== undefined &&
            !reuseArg.startsWith('-')
          ) {
            i++;
          }
          continue;
        }

        if (token === '--amend') {
          // If amending without explicit message or file, flag as dynamic reuse
          const hasExplicitMessage = hasMessageOrFileFlag(tokens.slice(subcmdIndex + 1));
          if (!hasExplicitMessage) {
            result.hasDynamicInput = true;
          }
          continue;
        }

        // --trailer <val>, --trailer=<val>
        const trailerArg = tokens[i + 1];
        if (token === '--trailer' && trailerArg !== undefined) {
          result.extractedTexts.push(trailerArg);
          i++;
          continue;
        }
        if (token.startsWith('--trailer=')) {
          result.extractedTexts.push(token.slice('--trailer='.length));
          continue;
        }

        const nextIdx = parseMessageAndFileFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }

      return result;
    }

    // 2. git tag
    if (subcmd === 'tag') {
      const isTagListingOrDeleting = tokens.slice(subcmdIndex + 1).some((t) =>
        t === '-d' || t === '-D' || t === '--delete' ||
        t === '-v' || t === '--verify' ||
        t === '-l' || t === '--list'
      );
      if (!isTagListingOrDeleting) {
        let tagFound = false;
        for (let i = subcmdIndex + 1; i < tokens.length; i++) {
          const token = tokens[i];
          if (token === undefined) break; // unreachable: i < tokens.length

          const nextIdx = parseMessageAndFileFlags(tokens, i, result);
          if (nextIdx !== i) {
            i = nextIdx;
            continue;
          }

          if (token.startsWith('-')) {
            if (token === '-u' && i + 1 < tokens.length) {
              i++; // skip key-id argument
            }
            continue;
          }

          // First non-flag positional argument is the tag name
          if (!tagFound) {
            result.extractedTexts.push(token);
            tagFound = true;
          }
        }

        if (tagFound || result.extractedTexts.length > 0 || result.referencedFiles.length > 0 || result.hasDynamicInput) {
          result.isPublicSurfaceCommand = true;
          result.commandType = result.hasGitDirOrWorkTree ? 'git tag (with --git-dir/GIT_DIR)' : 'git tag';
          return result;
        }
      }
    }

    // 3. git merge
    if (subcmd === 'merge') {
      const isMergeStateCommand = tokens.slice(subcmdIndex + 1).some((t) =>
        t === '--abort' || t === '--continue' || t === '--quit'
      );
      if (!isMergeStateCommand) {
        let hasBranchRef = false;
        for (let i = subcmdIndex + 1; i < tokens.length; i++) {
          const token = tokens[i];
          if (token === undefined) break; // unreachable: i < tokens.length

          const nextIdx = parseMessageAndFileFlags(tokens, i, result);
          if (nextIdx !== i) {
            i = nextIdx;
            continue;
          }

          if (token.startsWith('-')) {
            if ((token === '-s' || token === '--strategy' || token === '-X' || token === '--strategy-option') && i + 1 < tokens.length) {
              i++; // skip strategy argument
            }
            continue;
          }

          // Non-flag arguments are merge source branch/commit refs
          result.extractedTexts.push(token);
          hasBranchRef = true;
        }

        if (hasBranchRef || result.extractedTexts.length > 0 || result.referencedFiles.length > 0 || result.hasDynamicInput) {
          result.isPublicSurfaceCommand = true;
          result.commandType = result.hasGitDirOrWorkTree ? 'git merge (with --git-dir/GIT_DIR)' : 'git merge';
          return result;
        }
      }
    }
  }

  // Find gh binary in tokens
  if (binary === 'gh') {
    if (cmdIdx + 1 >= tokens.length) {
      return result;
    }

    // Repository flags given before the command group (`gh -R x pr create`) or between the group
    // and the subcommand (`gh pr -R x create`) are moved after the subcommand, so the command is
    // recognised and every repository flag is read below.
    tokens = hoistGhRepositoryFlags(tokens, cmdIdx);

    // A gh command whose words the shell brace-expands (`gh pr create -R {a,b}/x`) cannot be read
    // statically: fail closed as dynamic input.
    if (hasUnquotedBraceExpansion(subcommand)) {
      result.hasDynamicInput = true;
    }

    // GH_HOST / GH_CONFIG_DIR / an enterprise token / HOME / XDG_CONFIG_HOME set for this
    // command change where, or as whom, gh posts: the target slug no longer names the repository
    // it seems to.
    if (GH_CONTEXT_ENV_VARS.some((name) => leadingEnv[name] !== undefined)) {
      result.setsGhContext = true;
    }

    // The target and whether the command is simple (see readGhTarget). Only a simple command's
    // target may exempt or skip it; every other command is scanned.
    const ghTarget = readGhTarget(tokens, cmdIdx, subcommand);
    if (ghTarget.repo) {
      result.targetRepo = ghTarget.repo;
    }
    result.ghSimple = ghTarget.simple;

    // A pr / issue / release / gist / repo command whose verb cannot be determined (a flag other
    // than a repository flag before it: `gh pr --body x comment 7`) is a public surface all the
    // same: scan every word of it, and any file it names.
    const ghGroupWord = tokens[cmdIdx + 1] ?? '';
    if (!ghTarget.verbKnown && (GH_VERB_GROUPS.has(ghGroupWord) || ghGroupWord.startsWith('-'))) {
      markWholeGhCommandScanned(result, tokens, cmdIdx, `gh ${ghGroupWord} (verb not determined)`);
      return result;
    }

    const sub1 = tokens[cmdIdx + 1];
    const sub2 = cmdIdx + 2 < tokens.length ? tokens[cmdIdx + 2] : '';

    // 1. gh pr create
    if (sub1 === 'pr' && sub2 === 'create') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh pr create';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const token = tokens[i];
        if (token === undefined) break; // unreachable: i < tokens.length
        if (token === '-f' || token === '--fill' || token.startsWith('--fill-')) {
          result.hasDynamicInput = true;
          continue;
        }
        let nextIdx = parseTitleFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
        nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 2. gh pr edit
    if (sub1 === 'pr' && sub2 === 'edit') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh pr edit';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        let nextIdx = parseTitleFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
        nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 3. gh pr review
    if (sub1 === 'pr' && sub2 === 'review') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh pr review';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 4. gh pr comment
    if (sub1 === 'pr' && sub2 === 'comment') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh pr comment';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 5. gh pr merge
    if (sub1 === 'pr' && sub2 === 'merge') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh pr merge';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const token = tokens[i];
        if (token === undefined) break; // unreachable: i < tokens.length
        const subjectArg = tokens[i + 1];
        if (token === '--subject' && subjectArg !== undefined) {
          result.extractedTexts.push(subjectArg);
          i++;
          continue;
        }
        if (token.startsWith('--subject=')) {
          result.extractedTexts.push(token.slice('--subject='.length));
          continue;
        }
        const nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 6. gh pr close
    if (sub1 === 'pr' && sub2 === 'close') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh pr close';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const nextIdx = parseCommentFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 7. gh issue create
    if (sub1 === 'issue' && sub2 === 'create') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh issue create';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        let nextIdx = parseTitleFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
        nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 8. gh issue edit
    if (sub1 === 'issue' && sub2 === 'edit') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh issue edit';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        let nextIdx = parseTitleFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
        nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 9. gh issue comment
    if (sub1 === 'issue' && sub2 === 'comment') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh issue comment';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const nextIdx = parseBodyFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 10. gh issue close
    if (sub1 === 'issue' && sub2 === 'close') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh issue close';

      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const nextIdx = parseCommentFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
      }
      return result;
    }

    // 11. gh release create
    if (sub1 === 'release' && sub2 === 'create') {
      result.isPublicSurfaceCommand = true;
      result.commandType = 'gh release create';

      let tagFound = false;
      for (let i = cmdIdx + 3; i < tokens.length; i++) {
        const token = tokens[i];
        if (token === undefined) break; // unreachable: i < tokens.length
        let nextIdx = parseTitleFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
        nextIdx = parseReleaseNotesFlags(tokens, i, result);
        if (nextIdx !== i) {
          i = nextIdx;
          continue;
        }
        if (token.startsWith('-')) {
          if (
            (token === '--target' || token === '--discussion-category' || token === '-R' || token === '--repo') &&
            i + 1 < tokens.length
          ) {
            i++;
          }
          continue;
        }
        // The first positional is the release tag; the others (asset names) are scanned too.
        result.extractedTexts.push(token);
        if (!tagFound) {
          tagFound = true;
        }
      }
      return result;
    }

    // 6. gh api
    if (sub1 === 'api') {
      const isGraphql = tokens.some((t) => t === 'graphql' || t.includes('/graphql'));

      // Option flags for `gh api` that consume the next token as their value
      const GH_API_VALUE_FLAGS = new Set([
        '--input',
        '-f',
        '-F',
        '--field',
        '--raw-field',
        '-H',
        '--header',
        '-X',
        '--method',
        '-q',
        '--jq',
        '-t',
        '--template',
        '--cache',
        '-p',
        '--preview',
      ]);

      for (let i = cmdIdx + 2; i < tokens.length; i++) {
        const token = tokens[i];
        if (token === undefined) break; // unreachable: i < tokens.length

        if (token.startsWith('-')) {
          if (GH_API_VALUE_FLAGS.has(token) && i + 1 < tokens.length) {
            i++; // skip option argument
          }
          continue;
        }

        // First non-flag positional argument is the API endpoint
        let endpoint = token.replace(/^(?:https?:\/\/[^/]+)?\/+/, '');
        // Strip optional v3 or api/v3 prefix
        endpoint = endpoint.replace(/^(?:api\/)?v3\/+/, '');
        result.apiEndpoint = endpoint.replace(/[?#].*$/, '');

        if (endpoint.startsWith('repos/')) {
          const parts = endpoint.slice('repos/'.length).split('/');
          if (parts.length >= 2) {
            const rawSlug = `${parts[0]}/${parts[1]}`.toLowerCase();
            // Do NOT treat literal placeholders like repos/{owner}/{repo}/... as an explicit target
            if (!rawSlug.includes('{')) {
              result.targetRepo = rawSlug;
            }
          }
          break;
        }
        const GITHUB_API_NON_REPO_ROUTES = new Set([
          'orgs',
          'users',
          'user',
          'teams',
          'gists',
          'notifications',
          'search',
          'rate_limit',
          'emojis',
          'events',
          'feeds',
          'issues',
          'markdown',
          'meta',
          'app',
          'installations',
        ]);

        const firstSlash = endpoint.indexOf('/');
        const firstSegment = (firstSlash === -1 ? endpoint : endpoint.slice(0, firstSlash)).toLowerCase();
        if (!GITHUB_API_NON_REPO_ROUTES.has(firstSegment) && /^[a-zA-Z0-9_.-]+\/[a-zA-Z0-9_.-]+/.test(endpoint)) {
          const parts = endpoint.split('/');
          result.targetRepo = `${parts[0]}/${parts[1]}`.toLowerCase();
          break;
        }

        // If literal endpoint is not graphql and has no placeholders, mark it so cwd remote does not exempt it
        if (!isGraphql) {
          result.isLiteralUnknownEndpoint = true;
        }
        break;
      }

      for (let i = cmdIdx + 2; i < tokens.length; i++) {
        const token = tokens[i];
        if (token === undefined) break; // unreachable: i < tokens.length
        const methodArg = tokens[i + 1];
        if ((token === '-X' || token === '--method') && methodArg !== undefined) {
          result.apiMethod = methodArg.toUpperCase();
        } else if (token.startsWith('--method=')) {
          result.apiMethod = token.slice('--method='.length).toUpperCase();
        } else if (/^-X[A-Za-z]+$/.test(token)) {
          result.apiMethod = token.slice(2).toUpperCase();
        }
      }

      for (let i = cmdIdx + 2; i < tokens.length; i++) {
        const token = tokens[i];
        if (token === undefined) break; // unreachable: i < tokens.length

        // --input <file>, --input=<file>
        const inputArg = tokens[i + 1];
        if (token === '--input' && inputArg !== undefined) {
          const file = inputArg;
          if (file === '-') {
            result.hasDynamicInput = true;
          } else {
            result.referencedFiles.push(file);
          }
          i++;
          continue;
        }
        if (token.startsWith('--input=')) {
          const file = token.slice('--input='.length);
          if (file === '-') {
            result.hasDynamicInput = true;
          } else {
            result.referencedFiles.push(file);
          }
          continue;
        }

        // -f <name>=<val>, -F <name>=<val>, --field <name>=<val>, --raw-field <name>=<val>
        const fieldArg = tokens[i + 1];
        if ((token === '-f' || token === '-F' || token === '--field' || token === '--raw-field') && fieldArg !== undefined) {
          const eqIdx = fieldArg.indexOf('=');
          if (eqIdx !== -1) {
            const val = fieldArg.slice(eqIdx + 1);
            if (val.startsWith('@')) {
              result.referencedFiles.push(val.slice(1));
            } else {
              result.extractedTexts.push(val);
            }
          }
          i++;
          continue;
        }

        // Attached short field forms: -fbody="...", -Fbody=@file, -fquery="...", etc.
        // Group 3 is `(.*)`, so it is a string (possibly empty) whenever the pattern matches.
        const attachedFieldVal = token.match(/^-([fF])([a-zA-Z0-9_.-]+)=(.*)$/s)?.[3];
        if (attachedFieldVal !== undefined) {
          const val = attachedFieldVal;
          if (val.startsWith('@')) {
            result.referencedFiles.push(val.slice(1));
          } else {
            result.extractedTexts.push(val);
          }
          continue;
        }

        // Group 2 is `(.*)`, so it is a string (possibly empty) whenever the pattern matches.
        const fieldVal = token.match(/^(?:--field|--raw-field)=(.*?)=(.*)$/s)?.[2];
        if (fieldVal !== undefined) {
          const val = fieldVal;
          if (val.startsWith('@')) {
            result.referencedFiles.push(val.slice(1));
          } else {
            result.extractedTexts.push(val);
          }
          continue;
        }

        if (isGraphql && token.includes('mutation')) {
          result.extractedTexts.push(token);
          result.isGraphqlMutation = true;
        }
      }

      // Check if GraphQL query string specifies a mutation
      if (isGraphql) {
        for (const t of result.extractedTexts) {
          if (/\bmutation\b/i.test(t)) {
            result.isGraphqlMutation = true;
            break;
          }
        }
        // If a GraphQL query is loaded from a file (--input or @file),
        // we cannot verify statically without reading the file.
        // Treat as a mutation so it is NEVER exempted from the tracker checkout.
        if (!result.isGraphqlMutation && result.referencedFiles.length > 0) {
          result.isGraphqlMutation = true;
        }
      }

      if (result.extractedTexts.length > 0 || result.referencedFiles.length > 0 || result.hasDynamicInput || result.isGraphqlMutation) {
        result.isPublicSurfaceCommand = true;
        result.commandType = 'gh api';
      }

      return result;
    }

    // Any other verb of a group that writes (`gh issue develop`, `gh pr ready`, `gh repo edit`,
    // ...) is a public surface too, unless it only reads: scan every word of it, and any file it
    // names. A scan blocks only when a forbidden term is present.
    if (sub1 !== undefined && GH_VERB_GROUPS.has(sub1) && !READ_ONLY_GH_VERBS.has(sub2 ?? '')) {
      markWholeGhCommandScanned(result, tokens, cmdIdx, `gh ${sub1} ${sub2 ?? ''}`.trim());
      return result;
    }
  }

  return result;
}

/**
 * Marks a gh command as a public surface whose every word is scanned. A file named by a file flag,
 * in any spelling (`-F x`, `-Fx`, `-F=x`, `--body-file x`, `--body-file=x`, the same for
 * `--notes-file`), must be read (unreadable fails closed); every other word that names a readable
 * file (`gh gist create notes.md`) is read and scanned too. `-` as a word is stdin: dynamic input.
 */
function markWholeGhCommandScanned(result: ParsedSubcommand, tokens: string[], ghIdx: number, commandType: string): void {
  result.isPublicSurfaceCommand = true;
  result.commandType = commandType;
  result.optionalFiles = result.optionalFiles ?? [];
  for (let i = ghIdx + 1; i < tokens.length; i++) {
    const token = tokens[i] ?? '';
    if (['-F', '--body-file', '--notes-file'].includes(token) && i + 1 < tokens.length) {
      const file = tokens[i + 1] ?? '';
      if (file === '-') result.hasDynamicInput = true;
      else result.referencedFiles.push(file);
      i++;
    } else if (token.startsWith('--body-file=') || token.startsWith('--notes-file=')) {
      result.referencedFiles.push(token.slice(token.indexOf('=') + 1));
    } else if (token.startsWith('-F') && token.length > 2) {
      result.referencedFiles.push(token.slice(token.startsWith('-F=') ? 3 : 2));
    } else if (token === '-') {
      result.hasDynamicInput = true;
    } else {
      result.extractedTexts.push(token);
      if (!token.startsWith('-')) {
        result.optionalFiles.push(token);
      }
    }
  }
}

/**
 * What a directory's `.git/config` says about it. It only widens the scan (an upstream remote)
 * or picks a candidate for the remote pass, which reads the remotes from `git remote -v`.
 */
export interface RemoteInfo {
  hasTrackerRemote?: boolean;
  isUpstream: boolean;
  determined: boolean;
  detectedUpstreamSlug?: string;
}

/**
 * Inspects a directory's .git/config to determine if it points to tracker_repo or upstream_repo.
 * Strict exact owner/repo slug matching is enforced (no substring .includes).
 * If both remotes exist, upstream takes precedence.
 */
export async function inspectDirectoryRemote(
  dir: string | undefined,
  projectConfig: ProjectRepos,
  readFile?: FileReader
): Promise<RemoteInfo> {
  if (!readFile) {
    return { isUpstream: false, determined: false };
  }

  const gitConfigPath = resolvePath(dir, '.git/config');
  let configContent: string | null = null;
  try {
    const raw = await readFile(gitConfigPath);
    if (raw && typeof raw === 'string') {
      configContent = raw;
    }
  } catch {
    configContent = null;
  }

  // If reading .git/config failed, check if .git is a worktree gitdir file
  if (!configContent) {
    try {
      const gitFilePath = resolvePath(dir, '.git');
      const gitFileContent = await readFile(gitFilePath);
      if (gitFileContent && typeof gitFileContent === 'string') {
        // The capture group is `+`, so it is a non-empty string whenever the pattern matches.
        const gitDirTarget = gitFileContent.match(/gitdir:\s*([^\r\n]+)/i)?.[1];
        if (gitDirTarget) {
          const resolvedGitDir = resolvePath(dir, gitDirTarget.trim());
          const commonDir = resolvedGitDir.replace(/[\\/]worktrees[\\/][^\\/]+$/, '');
          const candidateConfigPaths = [
            resolvePath(commonDir, 'config'),
            resolvePath(resolvedGitDir, 'config'),
          ];
          for (const cfgPath of candidateConfigPaths) {
            try {
              const raw = await readFile(cfgPath);
              if (raw && typeof raw === 'string' && /url\s*=/i.test(raw)) {
                configContent = raw;
                break;
              }
              if (!configContent && raw && typeof raw === 'string') {
                configContent = raw;
              }
            } catch {
              // Try next candidate
            }
          }
        }
      }
    } catch {
      configContent = null;
    }
  }

  if (!configContent) {
    return { isUpstream: false, determined: false };
  }

  try {
    const configLower = configContent.toLowerCase();
    const urlMatches = configLower.matchAll(/url\s*=\s*([^\r\n]+)/g);
    const urls: string[] = [];
    for (const m of urlMatches) {
      // The capture group is `+`, so it is always set on a match.
      const url = m[1];
      if (url !== undefined) urls.push(url.trim());
    }

    if (urls.length === 0) {
      return { isUpstream: false, determined: false };
    }

    const trackerSlug = projectConfig.trackerRepo?.toLowerCase();
    const upstreamSlug = projectConfig.upstreamRepo?.toLowerCase();
    // The name is the last segment: cleanRepoSlug keeps the host of a repository on another one.
    const upstreamRepoName = upstreamSlug?.split('/').pop();
    const trackerRepoName = trackerSlug?.split('/').pop();

    const extractSlugFromUrl = (url: string): string | undefined => {
      if (!url) return undefined;
      let cleanUrl = url.trim();
      // Strip surrounding quotes
      if (
        (cleanUrl.startsWith('"') && cleanUrl.endsWith('"')) ||
        (cleanUrl.startsWith("'") && cleanUrl.endsWith("'"))
      ) {
        cleanUrl = cleanUrl.slice(1, -1).trim();
      }
      // Strip trailing inline comments (e.g. # comment or ; comment)
      cleanUrl = cleanUrl.replace(/\s+[#;].*$/, '').trim();
      // Strip trailing slashes
      cleanUrl = cleanUrl.replace(/\/+$/, '');
      // Strip trailing .git extension
      cleanUrl = cleanUrl.replace(/\.git$/, '');
      cleanUrl = cleanUrl.toLowerCase();
      const match = cleanUrl.match(/(?:[:/])([a-z0-9_.-]+\/[a-z0-9_.-]+)$/);
      return match ? match[1] : undefined;
    };

    let detectedUpstreamSlug: string | undefined = undefined;
    for (const u of urls) {
      const s = extractSlugFromUrl(u);
      if (s && s !== trackerSlug) {
        detectedUpstreamSlug = s;
        break;
      }
    }

    // Upstream match takes precedence over tracker match
    const isUpstream = upstreamSlug
      ? urls.some((u) => {
          const extracted = extractSlugFromUrl(u);
          return extracted === upstreamSlug || (upstreamRepoName && extracted?.endsWith(`/${upstreamRepoName}`));
        })
      : false;

    // Whether any remote is the tracker, whatever the precedence: a tracker clone with an
    // upstream remote added is still a tracker clone for anything that must not leak its text.
    const hasTrackerRemote = trackerSlug
      ? urls.some((u) => {
          const extracted = extractSlugFromUrl(u);
          return extracted === trackerSlug || Boolean(trackerRepoName && extracted?.endsWith(`/${trackerRepoName}`));
        })
      : false;
    const anySlugParsed = urls.some((u) => extractSlugFromUrl(u) !== undefined);

    return {
      hasTrackerRemote,
      isUpstream,
      determined: anySlugParsed,
      detectedUpstreamSlug,
    };
  } catch {
    return { isUpstream: false, determined: false };
  }
}

export interface EvaluationOptions {
  cwd?: string;
  isSessionRootFallback?: boolean;
  env?: { [key: string]: string | undefined };
  readFile?: FileReader;
  projectConfig?: ProjectRepos;
  /**
   * Runs the git and gh lookups that confirm an exemption (verifyProject, the destination's
   * visibility); absent, nothing is exempt and every command is scanned.
   */
  runCommand?: CommandRunner;
  /** The budget for those lookups; LOOKUP_BUDGET_MS when absent. */
  lookupBudgetMs?: number;
}

/**
 * Generates user-facing blocking reason without instructing agent how to bypass.
 */
export function generateBlockingReason(commandType: string, terms: string[]): string {
  const termList = terms.map((t) => `\`${t}\``).join(', ');
  return [
    `⛔ Apache Magpie Security Guard: Blocked public-surface command (${commandType}).`,
    `Found forbidden security disclosure term(s): ${termList}.`,
    '',
    'This hook is an automated guard against accidental public disclosure of embargoed security information,',
    'not a perimeter against deliberate circumvention.',
    '',
    'Confidentiality Rule (AGENTS.md & docs/security/fixing-security-issues.md):',
    'Public commits, tags, PR descriptions, and comments on upstream repositories must describe the change in neutral functional terms without mentioning CVE IDs or vulnerability classes before the coordinated disclosure advisory has shipped.',
    'If this is legitimate post-coordinated-disclosure maintenance, consult an Apache Magpie security-team maintainer to review and set the environment bypass.',
  ].join('\n');
}

/**
 * For a block caused only by framework names (or the bare word `CVE`), says why it did not pass.
 *
 * Framework names such as `generate-cve-json`, and the bare `CVE`, pass only on a command that provably targets
 * FRAMEWORK_REPO. When the target could not be established, a framework contributor otherwise
 * sees a bare "forbidden term" and rewords blind.
 *
 * The framework's own configuration also names a private tracker, so the hint is an allow-list,
 * not a list of exceptions. It is given only when all of these hold:
 * - the session's configured upstream is the framework itself, so an adopter's agent never
 *   learns how the exemption works;
 * - the command is one of HINTED_COMMAND_TYPES (no `gh api`, no `--git-dir` variant);
 * - the command's directory was identified as a framework checkout (not the tracker), and
 *   nothing redirected the command (`GH_REPO`, `GIT_DIR`, an earlier command on the line, the
 *   tracker fallback): the text is not tracker text;
 * - every match lies inside a framework name or is a FRAMEWORK_ALLOWED_TERMS word (the bare
 *   `CVE`): a real term (a CVE id, "vulnerability") gets the plain block.
 * In practice that is a session-root fallback inside a framework checkout.
 * It names no route to a repository (not a remote, a checkout or `--repo`): rewording always works.
 * Returns undefined when the hint does not apply.
 */
const HINTED_COMMAND_TYPES: ReadonlySet<string> = new Set([
  'git commit',
  'git tag',
  'git merge',
  'gh pr create',
  'gh pr edit',
  'gh pr review',
  'gh pr comment',
  'gh pr merge',
  'gh pr close',
  'gh issue create',
  'gh issue edit',
  'gh issue comment',
  'gh issue close',
]);

export function frameworkNameHint(
  parsed: ParsedSubcommand,
  context: {
    configuredUpstream?: string;
    effectiveTarget?: string;
    remotesAreFramework: boolean;
    remotesAreTracker: boolean;
    redirected: boolean;
    text: string;
  },
): string | undefined {
  if (context.configuredUpstream?.toLowerCase() !== FRAMEWORK_REPO) return undefined;
  if (!HINTED_COMMAND_TYPES.has(parsed.commandType) || parsed.hasDynamicInput) return undefined;
  if (!context.remotesAreFramework || context.remotesAreTracker || context.redirected) return undefined;
  if (context.effectiveTarget !== undefined) return undefined;
  if (findForbiddenTerms(context.text).length === 0) return undefined;
  if (findForbiddenTerms(context.text, { frameworkTarget: true, frameworkWords: true }).length > 0) return undefined;
  return (
    'Every matched term is part of a framework name (such as `generate-cve-json`) or a word the framework ' +
    `repository allows (${FRAMEWORK_ALLOWED_TERMS.map((t) => `\`${t}\``).join(', ')}). These pass ` +
    `only where the command's repository is established as ${FRAMEWORK_REPO}, and this command's could not ` +
    'be. Describe the change neutrally instead (for example "the record generator").'
  );
}

/**
 * For a blocked `gh api` write that has a vetted route, names that route.
 *
 * Advisory discussions and tracker comments are private surfaces whose text legitimately carries
 * the terms this guard scans for. The guard's decision does not change; the hint only names the
 * vetted-ops operation that performs the same write, and says the operation has to be granted to
 * the caller in the adopter's vetted-ops config, which is a maintainer's change, not the agent's.
 * Returns undefined when the endpoint has no vetted route.
 */
export function vettedRouteHint(parsed: ParsedSubcommand): string | undefined {
  if (parsed.commandType !== 'gh api' || !parsed.apiEndpoint) {
    return undefined;
  }
  const endpoint = parsed.apiEndpoint;
  const sendsFields = parsed.extractedTexts.length > 0 || parsed.referencedFiles.length > 0;
  const method = parsed.apiMethod ?? (sendsFields ? 'POST' : 'GET');
  const grant =
    'The calling skill needs that operation in its `[callers]` list in ' +
    '`.apache-magpie-overrides/tools/vetted-ops/config.toml`, and adding it is a maintainer\'s change. ' +
    'The body file goes under the policy\'s `workspace` (`vetted-op-read policy` prints it; see tools/vetted-ops/README.md).';

  const advisoryComments = endpoint.match(
    /^repos\/[^/]+\/[^/]+\/security-advisories\/(GHSA-[0-9a-z-]+)\/comments(\/\d+)?\/?$/i,
  );
  if (advisoryComments) {
    if (advisoryComments[2] || method === 'PATCH' || method === 'DELETE') {
      return 'No vetted operation edits or deletes an advisory comment; do that in the advisory web UI.';
    }
    return [
      'A security advisory discussion is private to its collaborators. Post the comment with the vetted operation instead:',
      `  vetted-op --caller <skill> advisory-comment ${advisoryComments[1]} <body-file>`,
      grant,
    ].join('\n');
  }

  if (/^repos\/[^/]+\/[^/]+\/security-advisories\/GHSA-[0-9a-z-]+\/?$/i.test(endpoint)) {
    return 'No vetted operation edits advisory record fields (`cve_id`, `credits`, `severity`, ...); edit them in the advisory web UI.';
  }

  const commentEdit = endpoint.match(/^repos\/[^/]+\/[^/]+\/issues\/comments\/(\d+)\/?$/);
  if (commentEdit && method === 'PATCH') {
    return [
      'If this comment is on the private tracker, edit it with the vetted operation instead:',
      `  vetted-op --caller <skill> comment-update ${commentEdit[1]} <body-file>`,
      grant,
    ].join('\n');
  }

  const issueComment = endpoint.match(/^repos\/[^/]+\/[^/]+\/issues\/(\d+)\/comments\/?$/);
  if (issueComment && method === 'POST') {
    return [
      'If this issue is on the private tracker, post the comment with the vetted operation instead:',
      `  vetted-op --caller <skill> issue-comment ${issueComment[1]} <body-file>`,
      grant,
    ].join('\n');
  }

  return undefined;
}

/**
 * Commands known to be purely read-only or harmless environment manipulations.
 * If any preceding command on a composite shell line is NOT in this set,
 * subsequent file reads (-F <file>) fail closed as dynamic input.
 */
const SAFE_READONLY_COMMANDS = new Set([
  'cd',
  'pushd',
  'popd',
  'dirs',
  'pwd',
  'test',
  '[',
  'echo',
  'printf',
  'cat',
  'ls',
  'true',
  'false',
  ':',
  'export',
  'set',
  'unset',
  'readonly',
]);

/**
 * Commands that cannot change the shell's environment or the repository's configuration for the
 * commands after them on the line. `cd` changes only the directory, which the evaluation loop
 * tracks itself (`pushd` / `popd` are not tracked, so they are not here). `git` is allowed only
 * with a read-or-stage subcommand ({@link REPOSITORY_PRESERVING_GIT_SUBCOMMANDS}): others, such as
 * `git remote set-url` or `git config`, can repoint a later command at another repository.
 */
const ENVIRONMENT_PRESERVING_COMMANDS = new Set([
  'git',
  'echo',
  'test',
  '[',
  'true',
  'false',
  ':',
  'pwd',
  'ls',
  'cat',
  'cd',
]);

const REPOSITORY_PRESERVING_GIT_SUBCOMMANDS = new Set(['add', 'status', 'diff', 'log', 'show']);

/**
 * Environment variables that choose which repository git or gh acts on. Set in the session's own
 * environment, any of them removes the directory-based exemption for every bare git / gh command.
 */
const REPOSITORY_SELECTING_ENV_VARS = [
  'GH_REPO',
  'GH_HOST',
  'GIT_DIR',
  'GIT_WORK_TREE',
  'GIT_COMMON_DIR',
  'GIT_INDEX_FILE',
  'GIT_OBJECT_DIRECTORY',
  'GIT_ALTERNATE_OBJECT_DIRECTORIES',
  'GIT_NAMESPACE',
  'GIT_CEILING_DIRECTORIES',
  'GIT_CONFIG_GLOBAL',
  'GIT_CONFIG_SYSTEM',
  'GIT_CONFIG_COUNT',
];

/** `gh <noun> <verb>` verbs that only read (`gh issue view`); others, such as `gh repo set-default`, can repoint gh. */
const READ_ONLY_GH_VERBS = new Set(['view', 'list', 'status', 'diff']);

/**
 * True when a subcommand may change which repository a LATER git or gh subcommand on the line acts
 * on, without changing directory. An allow-list, failing closed: the shell has too many ways to
 * change the environment (`export GIT_DIR=...` and its `builtin` / `command` / `declare` / `+=`
 * forms, `export GH_REPO=...`, `eval`, `source`, function and alias definitions, `PATH=...`, ...)
 * for a deny-list to stay complete. So only a segment whose command is on
 * {@link ENVIRONMENT_PRESERVING_COMMANDS}, with no leading variable assignment,
 * keeps a later git or gh command's directory-based exemption. A legitimate tracker commit is run
 * on its own or after one of those.
 */
function mayRedirectLaterCommands(subcommand: string): boolean {
  // Any output redirection, expansion, command substitution or process substitution can run, write
  // or assign something (`printf ... > .git/config`, `echo $(git remote set-url ...)`,
  // `echo ${GH_REPO:=...}`) before the later command runs, while remote inspection already read
  // the old state: fail closed on all of them.
  if (/[>`$]|<\(/.test(subcommand)) {
    return true;
  }
  // A brace group runs in the current shell; its braces change nothing themselves.
  const words = tokenizeShellWords(subcommand.trim()).filter((w) => w !== '{' && w !== '}');
  const command = words[0];
  if (command === undefined) {
    return false;
  }
  if (command === 'gh') {
    return !READ_ONLY_GH_VERBS.has(words[2] ?? '');
  }
  if (!ENVIRONMENT_PRESERVING_COMMANDS.has(command)) {
    return true; // includes a leading `VAR=value`, `export`, `builtin`, `eval`, `if`, `f() {`, ...
  }
  if (command === 'cd') {
    // Only a plain `cd <dir>` is tracked as a directory change; `cd a b` fails (too many operands)
    // and leaves the shell where it was, and options or `cd -` move it somewhere the tracking
    // does not model. A missing operand counts as a redirect (fail closed).
    const cdTarget = words[1];
    return words.length !== 2 || cdTarget === undefined || cdTarget.startsWith('-');
  }
  if (command === 'git') {
    // `git diff --output=.git/config` writes a file; any `--output` / `-o` option disqualifies.
    return (
      !REPOSITORY_PRESERVING_GIT_SUBCOMMANDS.has(words[1] ?? '') ||
      words.slice(2).some((w) => w.startsWith('--output') || w === '-o')
    );
  }
  return false;
}


/**
 * Evaluates whether a public-surface command violates embargo terms.
 * Evaluates per subcommand, respects project.md config for tracker/upstream resolution,
 * tracks cd directory transitions across subcommands, fails closed on unreadable files,
 * dynamic pipelines, and indeterminate repositories, and honours only human-set environment escape hatches.
 */
export async function evaluatePublicSurfaceCommand(
  commandLine: string,
  options?: EvaluationOptions
): Promise<{ blocked: boolean; matchedTerms: string[]; reason?: string }> {
  // Deterministic escape hatch: honour ONLY environment variable set by human before session
  if (options?.env?.MAGPIE_ALLOW_EMBARGO_TERMS === '1') {
    return { blocked: false, matchedTerms: [] };
  }

  if (!commandLine || typeof commandLine !== 'string') {
    return { blocked: false, matchedTerms: [] };
  }

  // Split command line into individual subcommands preserving operators
  const subcommands = splitShellSubcommands(commandLine);

  let virtualCwd: string | undefined = options?.cwd;
  const subshellCwdStack: (string | undefined)[] = [];
  const seenRedirectedFiles = new Set<string>();
  let hasPotentiallyMutatingPriorCommand = false;
  // Set once an earlier subcommand on the line may have changed the environment (a GIT_* / GH_*
  // variable, or an opaque builtin), which can point a later bare git or gh command at another
  // repository without changing directory.
  let hasPriorRedirect = REPOSITORY_SELECTING_ENV_VARS.some((name) => Boolean(options?.env?.[name]));
  // The same, for earlier segments of this line only (`export GH_HOST=...`, `eval`, `source`, a
  // conditional `cd`, ...), not the inherited environment.
  let priorSegmentRedirect = false;
  // The lookups that confirm an exemption run in the hook's own environment, so an inherited
  // variable that repoints git or gh would repoint them too: then nothing is exempt.
  // GIT_CONFIG_PARAMETERS carries inherited `-c` settings: GIT_SAFE_OPTIONS overrides only the
  // keys it names, so an inherited `url.<base>.insteadOf` would still rewrite `git remote -v`.
  const lookupsTrusted = ![...REPOSITORY_SELECTING_ENV_VARS, ...GH_CONTEXT_ENV_VARS, 'GIT_CONFIG_PARAMETERS'].some(
    (name) => name !== 'HOME' && Boolean(options?.env?.[name])
  );
  const lookup = createLookup(lookupsTrusted ? options?.runCommand : undefined, options?.lookupBudgetMs);

  let hasSeenConditional = false;
  let hasSeenPipeOrBackground = false;
  subcommandLoop: for (const item of subcommands) {
    if (item.subshellDepthDeltaBefore) {
      for (let d = 0; d < item.subshellDepthDeltaBefore; d++) {
        subshellCwdStack.push(virtualCwd);
      }
    }

    if (item.hasUnclosedQuoteWithBinary) {
      return {
        blocked: true,
        matchedTerms: ['unclosed quote', 'dynamic input'],
        reason:
          '⛔ Apache Magpie Security Guard: Blocked command with unclosed quote containing git/gh binary to prevent quote-blinded bypass.',
      };
    }

    const finishSubcommand = () => {
      if (item.subshellDepthDeltaAfter) {
        for (let d = 0; d < item.subshellDepthDeltaAfter; d++) {
          virtualCwd = subshellCwdStack.pop();
        }
      }
    };

    const rawSub = item.raw;
    const parsed = parseSubcommand(rawSub);
    const redirectedByEarlierSegment = priorSegmentRedirect;
    const isRedirectedByPriorCommand =
      // An own-environment git or gh command (`GIT_COMMON_DIR=... git tag`, `env ... git tag`, after
      // any prefix): parseSubcommand acts only on GIT_DIR / GIT_WORK_TREE, and git reads many more.
      // An expansion or substitution inside the git or gh command itself (`gh issue create -t
      // "$(git remote set-url ...)"`, `"${GH_REPO:=...}"`, `>(...)`) runs before the command
      // resolves its repository; same fail-closed set as mayRedirectLaterCommands.
      (hasPriorRedirect || parsed.setsOwnEnvironment === true || /[`$]|[<>]\(/.test(rawSub)) &&
      (parsed.commandType.startsWith('git ') || parsed.commandType.startsWith('gh '));
    // The directory tracking follows every `cd`, but once an `&&` or `||` has appeared on the line a
    // later `cd` may run only conditionally (`false && cd /tracker`, `cd /upstream || cd /tracker`,
    // `false && { true; cd /tracker; }`), so the tracked directory can disagree with the shell:
    // any such `cd`, or anything followed by `||`, is a redirect.
    const isConditionalCd = Boolean(parsed.cdDir) && hasSeenConditional;
    // With CDPATH set, `cd name` searches the CDPATH entries before the current directory, so the
    // tracked directory can name a different checkout than the one the shell lands in. Bash skips
    // the search only for `/...`, `.`, `..`, `./...` and `../...` (`.hidden` is still searched).
    const isCdPathCd =
      Boolean(parsed.cdDir) && Boolean(options?.env?.CDPATH) && !/^(\/|\.\.?(\/|$))/.test(parsed.cdDir ?? '');
    // A `cd` in a pipeline or a background job runs in a subshell and leaves the shell where it was.
    // `separatorAfter` shows only a `cd` that starts a pipeline; one in a later stage (`echo | cd x;`,
    // `echo | { true; cd x; }`) ends with `;`, so once a `|` or `&` has appeared any `cd` is a redirect,
    // as is one inside a group that is itself piped or backgrounded (`{ cd x; true; } | cat`).
    const isSubshellCd =
      Boolean(parsed.cdDir) &&
      (hasSeenPipeOrBackground ||
        item.inPipedOrBackgroundGroup === true ||
        item.separatorAfter === '|' ||
        item.separatorAfter === '&');
    if (
      mayRedirectLaterCommands(rawSub) ||
      item.separatorAfter === '||' ||
      isConditionalCd ||
      isCdPathCd ||
      isSubshellCd
    ) {
      hasPriorRedirect = true;
      priorSegmentRedirect = true;
    }
    if (item.separatorAfter === '&&' || item.separatorAfter === '||') {
      hasSeenConditional = true;
    }
    if (item.separatorAfter === '|' || item.separatorAfter === '&') {
      hasSeenPipeOrBackground = true;
    }

    // Track cd transitions: update virtualCwd across sequential operators (&&, ;, \n, ||)
    // Only exclude pipeline (|) and background (&) which run in subshells
    if (parsed.cdDir) {
      if (item.separatorAfter !== '|' && item.separatorAfter !== '&') {
        virtualCwd = resolvePath(virtualCwd, parsed.cdDir);
      }
      finishSubcommand();
      continue;
    }

    // Check if any referenced file was redirected into earlier in the same composite command,
    // or if an earlier command in the same line could have modified files (e.g. cp, mv, tee)
    if (parsed.referencedFiles.length > 0) {
      if (hasPotentiallyMutatingPriorCommand) {
        parsed.hasDynamicInput = true;
      }
      for (const ref of parsed.referencedFiles) {
        const resolved = resolvePath(virtualCwd, ref);
        if (seenRedirectedFiles.has(resolved) || seenRedirectedFiles.has(ref)) {
          parsed.hasDynamicInput = true;
        }
      }
    }

    // Record newly redirected files from this subcommand
    for (const red of parsed.redirectedFiles) {
      seenRedirectedFiles.add(resolvePath(virtualCwd, red));
      seenRedirectedFiles.add(red);
    }

    // If this subcommand is not a public surface command, check if it could mutate files
    if (!parsed.isPublicSurfaceCommand) {
      const subWords = tokenizeShellWords(rawSub.trim());
      let priorBinary = '';
      for (const w of subWords) {
        if (/^[a-zA-Z_][a-zA-Z0-9_]*=/.test(w)) continue;
        priorBinary = w.split(/[/\\]/).pop()?.toLowerCase().replace(/\.exe$/, '') ?? w.toLowerCase();
        break;
      }
      if (!priorBinary || !SAFE_READONLY_COMMANDS.has(priorBinary) || parsed.redirectedFiles.length > 0) {
        hasPotentiallyMutatingPriorCommand = true;
      }
      finishSubcommand();
      continue;
    }

    // Resolve git -C relative to virtualCwd, not bare
    const effectiveDir = parsed.gitCwd ? resolvePath(virtualCwd, parsed.gitCwd) : virtualCwd;

    // Resolve project configuration (tracker_repo, upstream_repo, upstream_clone) for this subcommand's scope
    const projectConfig = options?.projectConfig ?? (await resolveProjectConfig(options?.readFile, effectiveDir, options?.env));
    const trackerRepo = projectConfig.trackerRepo?.toLowerCase();
    let upstreamRepo = projectConfig.upstreamRepo?.toLowerCase();
    // Set when the command runs in what looks like the tracker checkout under the session-root fallback.
    let trackerFallbackHint: string | undefined;
    // Set when a gh command without a repository flag runs in what looks like the tracker checkout.
    let trackerHint: string | undefined;

    // Exemptions rest only on what the agent cannot write. The local manifests and user.md
    // (projectConfig) and the directory's remotes may only widen the scan; a candidate found
    // below is confirmed by verifyProject (git HEAD and GitHub) only when the subcommand would
    // otherwise be blocked, so GitHub is asked only then. Any failed lookup means no exemption.
    //   'target': an explicit target that is the verified private tracker, or a repository
    //     that is neither an upstream nor a fork of one, under the name written or any name GitHub
    //     gives it (the tracker's GitHub manifest must name the upstream, and local values may
    //     only add upstreams);
    //   'remote': a git command (commit, tag, merge) in a checkout whose remotes, as
    //     `git remote -v` resolves them, are on the same terms neither an upstream nor a fork of
    //     one. Never a gh command without a target, nor under the session-root fallback.
    let exemption: 'target' | 'remote' | undefined;

    // A target is trusted only when the command is a simple gh command (readGhTarget), sets none
    // of GH_CONTEXT_ENV_VARS, inherits none of them but HOME, and follows no earlier segment of
    // the line that may have changed the environment. Everything else is scanned.
    const targetTrusted =
      parsed.ghSimple === true &&
      parsed.setsGhContext !== true &&
      !GH_CONTEXT_ENV_VARS.some((name) => name !== 'HOME' && Boolean(options?.env?.[name])) &&
      !redirectedByEarlierSegment;

    // 1. An explicit target. GraphQL mutations address resources by global Node IDs, which the
    // hook cannot resolve; therefore a GraphQL mutation is NEVER exempt, whatever its target.
    if (parsed.targetRepo) {
      if (/[$`]/.test(parsed.targetRepo)) {
        // A target holding shell variables ($VAR, `cmd`) fails closed as dynamic input.
        parsed.hasDynamicInput = true;
      } else if (targetTrusted && !parsed.isGraphqlMutation && isPlainSlug(parsed.targetRepo)) {
        // `github.com/org/proj`, a URL or `org/proj.git` names a repository under another
        // spelling: scanned, never compared by name.
        exemption = 'target';
      }
    }

    // 2. Check if working directory is inside the configured upstream_clone path
    let isWorkingDirUpstreamClone = false;
    if (projectConfig.upstreamClonePath) {
      const normClone = projectConfig.upstreamClonePath.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase();
      const normDir = (effectiveDir || '.').replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase();
      if (normDir === normClone || normDir.startsWith(`${normClone}/`)) {
        isWorkingDirUpstreamClone = true;
      }
    }

    // 3. Inspect directory remote from .git/config
    let remoteInfo: RemoteInfo = {
      isUpstream: isWorkingDirUpstreamClone,
      determined: isWorkingDirUpstreamClone,
    };

    if (options?.readFile) {
      const inspected = await inspectDirectoryRemote(effectiveDir, projectConfig, options.readFile);
      if (inspected.determined) {
        remoteInfo = inspected;
        if (isWorkingDirUpstreamClone) {
          remoteInfo.isUpstream = true;
        }
      }
      if (!upstreamRepo && isWorkingDirUpstreamClone && remoteInfo.detectedUpstreamSlug) {
        upstreamRepo = remoteInfo.detectedUpstreamSlug.toLowerCase();
      }
    }

    // Whether the command's repository context is redirected away from the directory it
    // runs in, so the directory's remote says nothing about where it lands. Shared by the
    // remote exemption (step 4) and the framework-identifier check below.
    const repoContextRedirected = isRepoContextRedirected(parsed, isRedirectedByPriorCommand);

    // 4. For commands without explicit repo flag, determine repository from git context
    if (!parsed.targetRepo) {
      // GraphQL mutations address resources by global Node IDs, which the hook cannot resolve.
      // Therefore, a GraphQL mutation is NEVER exempt, whatever the directory.
      if (parsed.isGraphqlMutation) {
        // Proceed directly to inspection
      } else if (repoContextRedirected) {
        // Repository context is redirected or indeterminate — cwd remoteInfo cannot exempt it
        // Proceed directly to inspection and dynamic-input fail-closed check
      } else if (parsed.commandType.startsWith('gh ') && parsed.commandType !== 'gh api' && !targetTrusted) {
        // A gh command that is not simple (a selector positional, an unknown flag, ...), or runs
        // under a gh context variable or after an earlier env-changing segment, may not post to
        // the directory's repository: scan it.
      } else if (remoteInfo.determined && !remoteInfo.isUpstream && !parsed.isLiteralUnknownEndpoint) {
        if (options?.isSessionRootFallback) {
          // Under the session-root fallback the directory is where the session started, and the
          // command may run after an earlier `cd ../<upstream>`: scan it.
          if (remoteInfo.hasTrackerRemote) trackerFallbackHint = trackerRepo;
        } else if (parsed.commandType.startsWith('gh ')) {
          // gh picks the repository from more than the remotes git lists (the
          // `remote.<name>.gh-resolved` setting, ssh host aliases), all in agent-writable config:
          // a gh command passes only by naming its repository.
          if (remoteInfo.hasTrackerRemote && trackerRepo && isPlainSlug(trackerRepo)) trackerHint = trackerRepo;
        } else {
          exemption = 'remote';
        }
      }
    }

    let exemptionAnswer: Promise<boolean> | undefined;
    const exemptionHolds = (): Promise<boolean> => {
      exemptionAnswer ??= (async () => {
        if (!exemption) return false;
        const verified = await verifyProject(lookup, effectiveDir);
        if (!verified) return false;
        // The upstreams whose names GitHub is asked for, and every upstream a repository is
        // compared with: a local upstream_repo that is not a plain `owner/name` (on another host)
        // is compared by its name only, never looked up.
        const upstreams = new Set([...verified.githubUpstreams, ...verified.localUpstreams]);
        if (upstreamRepo && isPlainSlug(upstreamRepo)) upstreams.add(upstreamRepo);
        const compared = new Set(upstreams);
        if (upstreamRepo) compared.add(upstreamRepo);
        if (exemption === 'target' && parsed.targetRepo === verified.tracker) {
          return !compared.has(verified.tracker) && verified.tracker !== FRAMEWORK_REPO;
        }
        // Unrelated only against a known upstream: with none on GitHub, any target may be it.
        if (verified.githubUpstreams.size === 0) return false;
        // The directory's repositories as git resolves them (`insteadOf`, `pushurl`), not as
        // `.git/config` spells them.
        let repos: string[] = [parsed.targetRepo ?? ''];
        if (exemption === 'remote') {
          const listed = await lookup(['git', 'remote', '-v'], effectiveDir);
          repos = (listed === null ? null : remoteSlugsFromGit(listed)) ?? [];
        }
        if (repos.length === 0 || repos.some((repo) => isUpstreamOrFork(repo, compared))) return false;
        // Each name lookup is a `gh api` call on the host, and the agent can add remotes or
        // upstreams at will: past a few repositories, scan instead of looking them up.
        const distinct = [...new Set(repos)];
        if (distinct.length > MAX_NAMED_REPOSITORIES || upstreams.size > MAX_NAMED_REPOSITORIES) return false;
        // A renamed or transferred repository answers to its old name, and a fork may carry
        // another name: compare the names GitHub gives each repository with the names GitHub
        // gives each upstream, so a manifest that still spells the upstream's old name keeps it.
        const [upstreamNames, named] = await Promise.all([
          Promise.all([...upstreams].map((up) => githubRepositoryNames(lookup, up))),
          Promise.all(distinct.map((repo) => githubRepositoryNames(lookup, repo))),
        ]);
        if (upstreamNames.some((names) => names === null)) return false;
        for (const names of upstreamNames) for (const name of names ?? []) compared.add(name);
        return named.every((names) => names !== null && !names.some((name) => isUpstreamOrFork(name, compared)));
      })();
      return exemptionAnswer;
    };

    // If dynamic input (stdin -, heredoc, command substitution, variable, pipe, gh pr create --fill, git commit --amend/reuse) is present
    if (parsed.hasDynamicInput) {
      if (await exemptionHolds()) {
        finishSubcommand();
        continue;
      }
      // First check if the commandLine itself explicitly carries forbidden terms
      const dynamicTerms = findForbiddenTerms(commandLine);
      if (dynamicTerms.length > 0) {
        const uniqueTerms = Array.from(new Set(dynamicTerms));
        return {
          blocked: true,
          matchedTerms: uniqueTerms,
          reason: generateBlockingReason(parsed.commandType, uniqueTerms),
        };
      }

      // If this was a wrapped command (e.g. sudo git, nohup git), provide specific message
      if (parsed.commandType.startsWith('wrapped command')) {
        return {
          blocked: true,
          matchedTerms: ['dynamic input', 'wrapped command'],
          reason: `⛔ Apache Magpie Security Guard: Blocked public-surface command (${parsed.commandType}). Invocations wrapped by sudo, nohup, timeout, xargs, etc. cannot be verified deterministically before publication. Run the git or gh command directly.`,
        };
      }

      // Dynamic input without explicit terms in command line: fail closed
      return {
        blocked: true,
        matchedTerms: ['dynamic input'],
        reason: `⛔ Apache Magpie Security Guard: Blocked public-surface command (${parsed.commandType}) with indeterminate dynamic input. Content constructed from variables ($VAR), command substitution ($(..)), stdin (-), or automated reuse (--amend/--fill) cannot be verified deterministically before publication. Provide the text explicitly or via an inspectable file (-F <file>).`,
      };
    }

    const candidateTexts: string[] = [...parsed.extractedTexts];

    // Read and verify referenced message files
    for (const file of parsed.referencedFiles) {
      const resolvedPath = resolvePath(effectiveDir, file);
      if (!options?.readFile) {
        if (await exemptionHolds()) {
          finishSubcommand();
          continue subcommandLoop;
        }
        return {
          blocked: true,
          matchedTerms: [],
          reason: `⛔ Apache Magpie Security Guard: Blocked public-surface command (${parsed.commandType}). Referenced message file cannot be read: \`${resolvedPath}\`.`,
        };
      }

      try {
        const content = await options.readFile(resolvedPath);
        if (content === null || content === undefined || typeof content !== 'string') {
          if (await exemptionHolds()) {
            finishSubcommand();
            continue subcommandLoop;
          }
          return {
            blocked: true,
            matchedTerms: [],
            reason: `⛔ Apache Magpie Security Guard: Blocked public-surface command (${parsed.commandType}). Referenced message file could not be read: \`${resolvedPath}\`.`,
          };
        }
        candidateTexts.push(content);
      } catch {
        if (await exemptionHolds()) {
          finishSubcommand();
          continue subcommandLoop;
        }
        return {
          blocked: true,
          matchedTerms: [],
          reason: `⛔ Apache Magpie Security Guard: Blocked public-surface command (${parsed.commandType}). Referenced message file could not be read: \`${resolvedPath}\`.`,
        };
      }
    }

    // Words that may name a file (the scan-whole fallback): scan the ones that do.
    if (options?.readFile) {
      for (const file of parsed.optionalFiles ?? []) {
        try {
          const content = await options.readFile(resolvePath(effectiveDir, file));
          if (typeof content === 'string') {
            candidateTexts.push(content);
          }
        } catch {
          // Not a readable file: the word itself is scanned already.
        }
      }
    }

    // Check for forbidden terms. The framework's own identifiers are ignored only
    // when the command provably targets the framework repository: an explicit
    // `--repo apache/magpie`, or no repository flag in a checkout whose detected
    // upstream is the framework — and then only when the directory can be trusted
    // to name the repository (not redirected, not a session-root fallback). A
    // GraphQL mutation addresses node ids, so no repository can be proved for it.
    const cwdNamesRepo =
      !repoContextRedirected && !options?.isSessionRootFallback && remoteInfo.determined && remoteInfo.isUpstream;
    const effectiveTarget = parsed.targetRepo ?? (cwdNamesRepo ? upstreamRepo : undefined);
    const frameworkTarget =
      !parsed.hasDynamicInput && !parsed.isGraphqlMutation && effectiveTarget === FRAMEWORK_REPO;
    const combinedText = candidateTexts.join('\n');
    // The bare record word passes only when the target is also trusted: unlike an exact framework
    // name it is a real term, so a command whose repository an environment variable or an earlier
    // segment could steer (`targetTrusted` false) keeps it blocked.
    const matched = findForbiddenTerms(combinedText, {
      frameworkTarget,
      frameworkWords: frameworkTarget && targetTrusted,
    });

    if (matched.length > 0) {
      if (await exemptionHolds()) {
        finishSubcommand();
        continue;
      }
      const uniqueTerms = Array.from(new Set(matched));
      let reason = generateBlockingReason(parsed.commandType, uniqueTerms);
      const vettedHint = vettedRouteHint(parsed);
      if (vettedHint) {
        reason += `\n\n${vettedHint}`;
      }
      const nameHint = frameworkNameHint(parsed, {
        configuredUpstream: projectConfig.upstreamRepo,
        effectiveTarget,
        remotesAreFramework: remoteInfo.determined && remoteInfo.isUpstream,
        remotesAreTracker: Boolean(remoteInfo.hasTrackerRemote) || Boolean(trackerFallbackHint),
        redirected: repoContextRedirected,
        text: combinedText,
      });
      if (nameHint) {
        reason += `\n\n${nameHint}`;
      }
      if (exemption) {
        reason +=
          '\n\nThe private-tracker exemption and the pass for a repository unrelated to the upstream are read ' +
          "from the tracker's committed `.apache-magpie-overrides/project.md` on GitHub and from GitHub reporting " +
          'the tracker private; they could not be confirmed for this command, so it was scanned.';
      }
      if (trackerFallbackHint) {
        // The Bash tool call carries no cwd, so a command run in the tracker checkout cannot be
        // told apart from one run after an earlier `cd ../<upstream>`; an explicit target can.
        if (parsed.commandType.startsWith('git ')) {
          // git commit/tag/merge has no --repo flag; only the directory it runs in identifies the repository.
          reason +=
            '\nThe current directory of this command could not be determined, so the private-tracker exemption ' +
            'was not applied. A git command has no repository flag; the exemption needs a known working directory ' +
            'inside the tracker checkout.';
        } else if (isPlainSlug(trackerFallbackHint)) {
          // Only a plain `owner/name` target can be exempt (isPlainSlug); any other is scanned.
          reason += `\nIf this command targets the private tracker, name it explicitly: \`--repo ${trackerFallbackHint}\`.`;
        }
      } else if (trackerHint) {
        // gh may resolve the directory to another repository than its remotes say.
        reason += `\nIf this command targets the private tracker, name it explicitly: \`--repo ${trackerHint}\`.`;
      }
      return {
        blocked: true,
        matchedTerms: uniqueTerms,
        reason,
      };
    }

    finishSubcommand();
  }

  return { blocked: false, matchedTerms: [] };
}

/**
 * Registers the PreToolUse hook for Claude Code.
 * Intercepts Bash tool calls, parses commands, verifies embargo terms,
 * and returns { deny: reason } when embargo terms are detected.
 */
/**
 * The deny result for an evaluation, or null to let the command run.
 * Blocks on `blocked` alone: a block that lost its reason still blocks.
 */
export function denyFor(evaluation: { blocked: boolean; reason?: string }): { deny: string } | null {
  if (!evaluation.blocked) return null;
  return {
    deny:
      evaluation.reason ||
      'public-surface-scrub: this command would publish embargoed security content to a public surface.',
  };
}

/**
 * The deny result when evaluating a command threw, or null when a human set
 * MAGPIE_ALLOW_EMBARGO_TERMS=1 (the same escape hatch the evaluation honours).
 */
export function denyOnEvaluationError(
  error: unknown,
  env: { [key: string]: string | undefined }
): { deny: string } | null {
  if (env.MAGPIE_ALLOW_EMBARGO_TERMS === '1') return null;
  const detail = error instanceof Error ? error.message : String(error);
  return {
    deny:
      `public-surface-scrub: could not check this command (${detail}), so it is blocked. ` +
      'Report the error; a human may set MAGPIE_ALLOW_EMBARGO_TERMS=1 before the session to override.',
  };
}

export function register(on: any): void {
  on('tool.call', { tool: 'Bash' }, async ($: any, e: any, next: any) => {
    const command = e?.command;

    if (typeof command === 'string') {
      let initialCwd: string | undefined = e?.cwd || e?.directory;
      let isSessionRootFallback = false;
      if (!initialCwd) {
        // The Bash tool event carries no directory. $.session.cwd() is the session's current
        // directory: the shell's directory as left by earlier Bash calls (a `cd` that persists
        // across calls moves it), or the calling agent's own directory. $.session.root() is only
        // where the session started, so it is used just when the current directory is unknown.
        try {
          const current = await $.session.cwd();
          if (typeof current === 'string' && current) {
            initialCwd = current;
          }
        } catch {
          // $.session.cwd may be absent in mock harnesses or older engines
        }
      }
      if (!initialCwd) {
        try {
          initialCwd = await $.session.root();
          isSessionRootFallback = true;
        } catch {
          // $.session may be absent in mock harnesses
        }
      }
      let allowBypass: string | undefined;
      try {
        allowBypass = await $.env.get('MAGPIE_ALLOW_EMBARGO_TERMS');
      } catch {
        // $.env may be absent in mock harnesses
      }
      const hookEnv: { [key: string]: string | undefined } = allowBypass
        ? { MAGPIE_ALLOW_EMBARGO_TERMS: allowBypass }
        : {};
      // A repository-selecting variable inherited by the session (Claude launched with GH_REPO or
      // GIT_DIR set) repoints every bare git / gh command, whatever the directory says.
      // The mod API needs a literal name at every $.env.get call, so each variable is spelled out;
      // keep this list in step with REPOSITORY_SELECTING_ENV_VARS.
      const inherited: [string, () => Promise<string | undefined>][] = [
        ['GH_REPO', () => $.env.get('GH_REPO')],
        ['GH_HOST', () => $.env.get('GH_HOST')],
        // Not repository-selecting, but they change where or as whom gh posts (targetTrusted).
        ['GH_CONFIG_DIR', () => $.env.get('GH_CONFIG_DIR')],
        ['GH_ENTERPRISE_TOKEN', () => $.env.get('GH_ENTERPRISE_TOKEN')],
        ['GITHUB_ENTERPRISE_TOKEN', () => $.env.get('GITHUB_ENTERPRISE_TOKEN')],
        ['XDG_CONFIG_HOME', () => $.env.get('XDG_CONFIG_HOME')],
        ['GIT_DIR', () => $.env.get('GIT_DIR')],
        ['GIT_WORK_TREE', () => $.env.get('GIT_WORK_TREE')],
        ['GIT_COMMON_DIR', () => $.env.get('GIT_COMMON_DIR')],
        ['GIT_INDEX_FILE', () => $.env.get('GIT_INDEX_FILE')],
        ['GIT_OBJECT_DIRECTORY', () => $.env.get('GIT_OBJECT_DIRECTORY')],
        ['GIT_ALTERNATE_OBJECT_DIRECTORIES', () => $.env.get('GIT_ALTERNATE_OBJECT_DIRECTORIES')],
        ['GIT_NAMESPACE', () => $.env.get('GIT_NAMESPACE')],
        ['GIT_CEILING_DIRECTORIES', () => $.env.get('GIT_CEILING_DIRECTORIES')],
        ['GIT_CONFIG_GLOBAL', () => $.env.get('GIT_CONFIG_GLOBAL')],
        ['GIT_CONFIG_SYSTEM', () => $.env.get('GIT_CONFIG_SYSTEM')],
        ['GIT_CONFIG_COUNT', () => $.env.get('GIT_CONFIG_COUNT')],
        // Not repository-selecting by itself, but it moves a relative `cd` (see isCdPathCd).
        ['CDPATH', () => $.env.get('CDPATH')],
      ];
      for (const [name, read] of inherited) {
        try {
          const value = await read();
          if (value) hookEnv[name] = value;
        } catch {
          // $.env may be absent in mock harnesses
        }
      }
      let evaluation: { blocked: boolean; matchedTerms: string[]; reason?: string };
      try {
        evaluation = await evaluatePublicSurfaceCommand(command, {
          cwd: initialCwd,
          isSessionRootFallback,
          env: hookEnv,
          readFile: async (filePath: string) => {
            try {
              return await $.fs.read(filePath);
            } catch {
              return null;
            }
          },
          runCommand: scrubLookupRunner((argv, init) => $.process.run(argv, init)),
        });
      } catch (error) {
        // A gate that throws must not let the command through: fail closed,
        // unless a human set the documented escape hatch before the session.
        const denial = denyOnEvaluationError(error, hookEnv);
        if (denial) return denial;
        evaluation = { blocked: false, matchedTerms: [] };
      }

      const denial = denyFor(evaluation);
      if (denial) return denial;

      const observed = observeImportMdBashCommand(command, getImportMdState());
      if (observed.changed) {
        setImportMdState(observed.nextState);
        try {
          $.ui.invalidate({ component: 'AbovePrompt' });
        } catch {
          // $.ui may be absent in mock harnesses
        }
      }
    }

    if (typeof next === 'function') {
      return next(e);
    }
  });

  on('ui.render', { component: 'AbovePrompt' }, (_$: any, _e: any, next: any) => {
    const rendered = renderImportMdAbovePrompt(getImportMdState());
    if (rendered) {
      return rendered;
    }
    if (typeof next === 'function') {
      return next();
    }
  });

  registerSecurityTriageQueuePane(on);
  registerScanCurationPane(on);
}

export default register;
