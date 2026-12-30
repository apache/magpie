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

import { describe, test } from 'claude-code/testing';
import {
  ALWAYS_SCANNED_TERMS,
  FRAMEWORK_ALLOWED_TERMS,
  hasUnquotedBraceExpansion,
  hoistGhRepositoryFlags,
  readGhTarget,
  shellActiveText,
  denyFor,
  denyOnEvaluationError,
  evaluatePublicSurfaceCommand,
  findForbiddenTerms,
  frameworkNameHint,
  inspectDirectoryRemote,
  parseProjectManifest,
  parseSubcommand,
  register,
  resolvePath,
  resolveProjectConfig,
  splitShellCommands,
  stripFrameworkIdentifiers,
  createLookup,
  GIT_SAFE_OPTIONS,
  isPlainSlug,
  MAX_NAMED_REPOSITORIES,
  remoteSlugsFromGit,
  scrubLookupRunner,
  slugFromRemoteUrl,
  type CommandRunner,
} from './public-surface-scrub.js';
import PUBLIC_SURFACE_CORPUS from './public-surface-corpus.js';

/** A case of public-surface-corpus.ts; public-surface-corpus.md describes the fields. */
interface CorpusCase {
  name: string;
  command: string;
  cwd?: string;
  env?: { [key: string]: string };
  files?: { [path: string]: string };
  lookups?: { [key: string]: string };
  expect: { blocked: boolean; terms?: string[]; exactTerms?: string[] };
}

function assert(condition: any, message?: string): void {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

function assertStrictEqual(actual: any, expected: any, message?: string): void {
  if (actual !== expected) {
    throw new Error(message || `Expected ${JSON.stringify(expected)} but got ${JSON.stringify(actual)}`);
  }
}

function assertDeepStrictEqual(actual: any, expected: any): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`Expected deep equality: ${JSON.stringify(expected)} !== ${JSON.stringify(actual)}`);
  }
}

const HEAD_MANIFEST = 'git show HEAD:.apache-magpie-overrides/project.md';
const REMOTES = 'git remote -v';
/** The key of a git lookup: the hook runs each in the command's directory (absent: the session's). */
const gitIn = (dir: string | undefined, command: string) => `${command} @ ${dir ?? '(session directory)'}`;
/** `git remote -v` output naming each repository as an https remote. */
const remotesOutput = (...slugs: string[]) =>
  slugs
    .map((slug, i) => `r${i}\thttps://github.com/${slug}.git (fetch)\nr${i}\thttps://github.com/${slug}.git (push)\n`)
    .join('');
const githubManifest = (repo: string) =>
  `gh api repos/${repo}/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw`;
const githubVisibility = (repo: string) => `gh api repos/${repo} --jq .visibility`;
const githubNames = (repo: string) => `gh api repos/${repo} --jq [.full_name, .parent.full_name, .source.full_name]`;
/** GitHub's answer to githubNames: the repository's name after any redirect, its parent's and its source's. */
const namesAnswer = (name: string, parent: string | null = null, source: string | null = parent) =>
  `${JSON.stringify([name, parent, source])}\n`;
const manifest = (tracker: string, upstream?: string) =>
  `| Key | Value |\n|---|---|\n| \`tracker_repo\` | \`${tracker}\` |\n` +
  (upstream ? `| \`upstream_repo\` | \`${upstream}\` |\n` : '');

/**
 * Answers lookups by their joined argv, a git one also by its directory (gitIn); an unknown one
 * exits 1. Records every call's key in `calls`.
 */
function lookupRunner(answers: Record<string, string>, calls: string[] = []): CommandRunner {
  return async (argv, init) => {
    const key = argv[0] === 'git' ? gitIn(init?.cwd, argv.join(' ')) : argv.join(' ');
    calls.push(key);
    const stdout = answers[key];
    return stdout === undefined ? { exitCode: 1, stdout: '' } : { exitCode: 0, stdout };
  };
}

/**
 * The lookups of a project whose tracker GitHub confirms: HEAD of `dir` names the tracker, the
 * tracker's manifest on GitHub names itself and the upstream, and GitHub reports the tracker
 * private. With `remotes`, `git remote -v` in `dir` lists those repositories. GitHub knows the
 * upstream, each remote and each of `known` under that name, with no parent (githubNames).
 */
function verifiedAnswers(
  tracker = 'airflow-s/airflow-s',
  upstream = 'apache/airflow',
  dir?: string,
  remotes?: string[],
  known: string[] = []
): Record<string, string> {
  return {
    [gitIn(dir, HEAD_MANIFEST)]: manifest(tracker, upstream),
    [githubManifest(tracker)]: manifest(tracker, upstream),
    [githubVisibility(tracker)]: 'private\n',
    ...(remotes ? { [gitIn(dir, REMOTES)]: remotesOutput(...remotes) } : {}),
    ...Object.fromEntries([upstream, ...(remotes ?? []), ...known].map((repo) => [githubNames(repo), namesAnswer(repo)])),
  };
}

/**
 * Answers the hook's `$.process.run` lookups in a register() test, as lookupRunner does. A git
 * lookup must carry GIT_SAFE_OPTIONS and GIT_SAFE_ENV; one without is recorded as `UNPINNED ...`
 * and exits 1.
 */
function answerLookups(on: any, answers: Record<string, string>, calls: string[] = []): void {
  on('process.run', (_: any, e: any) => {
    let argv: string[] = [...e.argv];
    if (argv[0] === 'git') {
      const pins = argv.slice(1, 1 + GIT_SAFE_OPTIONS.length);
      if (JSON.stringify(pins) !== JSON.stringify(GIT_SAFE_OPTIONS) || e.init?.env?.GIT_NO_LAZY_FETCH !== '1') {
        calls.push(`UNPINNED ${argv.join(' ')}`);
        return { value: { exitCode: 1, stdout: '', stderr: '' } };
      }
      argv = ['git', ...argv.slice(1 + GIT_SAFE_OPTIONS.length)];
    }
    const key = argv[0] === 'git' ? gitIn(e.init?.cwd, argv.join(' ')) : argv.join(' ');
    calls.push(key);
    const stdout = answers[key];
    return { value: stdout === undefined ? { exitCode: 1, stdout: '', stderr: '' } : { exitCode: 0, stdout, stderr: '' } };
  });
}

/** Evaluation options that let the verified exemptions apply in `dir` (see verifiedAnswers). */
const verified = (tracker?: string, upstream?: string, dir?: string, remotes?: string[], known?: string[]) => ({
  runCommand: lookupRunner(verifiedAnswers(tracker, upstream, dir, remotes, known)),
});

describe('Deterministic Public-Surface Scrub mod (family:security)', () => {
  describe('findForbiddenTerms', () => {
    test('returns empty array on neutral behavioral changes', () => {
      assertDeepStrictEqual(findForbiddenTerms('Fix asset graph view leaking DAGs outside user permissions'), []);
      assertDeepStrictEqual(findForbiddenTerms('Add access_key and connection_string to DEFAULT_SENSITIVE_FIELDS'), []);
      assertDeepStrictEqual(findForbiddenTerms('Improve xcom value handling in extra links API'), []);
      assertDeepStrictEqual(findForbiddenTerms(''), []);
      assertDeepStrictEqual(findForbiddenTerms(null as any), []);
    });

    test('framework identifiers are ignored only when the caller says the target is the framework', () => {
      const text = 'Run security-cve-allocate, then generate-cve-json and cve-tool-vulnogram/oauth-api';
      assert(findForbiddenTerms(text).includes('CVE'));
      assertDeepStrictEqual(findForbiddenTerms(text, { frameworkTarget: true }), []);
    });

    test('identifier stripping is exact: ids, case variants and longer names still match', () => {
      for (const text of [
        'cve-allocate for CVE-2026-12345',
        'Advisory-view',
        'advisory-view-extra',
        'advisory-viewer',
        'x-advisory-view',
      ]) {
        assert(
          findForbiddenTerms(text, { frameworkTarget: true }).length > 0,
          `expected a hit in ${JSON.stringify(text)}`
        );
      }
      assert(findForbiddenTerms('cve-allocate: fix the vulnerability', { frameworkTarget: true }).includes('vulnerability'));
    });

    test('the bare record word passes only on a trusted framework target; ids, framing and other terms do not', () => {
      const words = { frameworkTarget: true, frameworkWords: true };
      for (const text of ['Read the CVE state', 'CVEs without a record', 'cves', 'CVE-allocate', 'cve-tool-x']) {
        assertDeepStrictEqual(findForbiddenTerms(text, words), []);
        assert(findForbiddenTerms(text).includes('CVE'), text);
        // A framework target alone only cuts out exact names: the word itself still needs a trusted target.
        assert(findForbiddenTerms(text, { frameworkTarget: true }).includes('CVE'), text);
        // frameworkWords means nothing without a framework target.
        assert(findForbiddenTerms(text, { frameworkWords: true }).includes('CVE'), text);
      }
      assertDeepStrictEqual(findForbiddenTerms('CVE wording for CVE-2026-12345', words), ['CVE id']);
      assertDeepStrictEqual(findForbiddenTerms('a CVE security fix', words), ['security fix']);
      assertDeepStrictEqual(findForbiddenTerms('the CVE vulnerability', words), ['vulnerability']);
      assertDeepStrictEqual(findForbiddenTerms('the CVE advisory', words), ['advisory']);
      assertDeepStrictEqual(findForbiddenTerms('a CVE exploit', words), ['exploit']);
    });

    test('an always-scanned term is never an allowed framework word', () => {
      assertStrictEqual(FRAMEWORK_ALLOWED_TERMS.some((label) => ALWAYS_SCANNED_TERMS.includes(label)), false);
      assertDeepStrictEqual([...FRAMEWORK_ALLOWED_TERMS], ['CVE']);
    });

    test('stripFrameworkIdentifiers removes whole identifiers in paths and prose', () => {
      assertStrictEqual(
        stripFrameworkIdentifiers('plugins/magpie-security/skills/cve-allocate/SKILL.md').includes('cve'),
        false
      );
      assertStrictEqual(stripFrameworkIdentifiers('`magpie-security:cve-allocate`.').includes('cve'), false);
      assertStrictEqual(stripFrameworkIdentifiers('cve_tool.py').includes('cve'), false);
      assertStrictEqual(stripFrameworkIdentifiers('cve-allocate-extra'), 'cve-allocate-extra');
    });

    test('detects CVE references', () => {
      const hits = findForbiddenTerms('Fix CVE-2026-12345 in connection test');
      assert(hits.includes('CVE id'));
      const bareHits = findForbiddenTerms('Address issue reported as cve');
      assert(bareHits.includes('CVE'));
    });

    test('detects vulnerability and security fix keywords (spaced and hyphenated)', () => {
      assert(findForbiddenTerms('Fix critical vulnerability in parsing logic').includes('vulnerability'));
      assert(findForbiddenTerms('close vulnerability').includes('vulnerability'));
      assert(findForbiddenTerms('Security fix for webserver endpoints').includes('security fix'));
      assert(findForbiddenTerms('Apply security-fix for session timeout').includes('security fix'));
      assert(findForbiddenTerms('security advisory draft').includes('advisory'));
      assert(findForbiddenTerms('Security advisory update').includes('advisory'));
      assert(findForbiddenTerms('Contact security@apache.org for details').includes('security@'));
    });

    test('detects vulnerability classes with whitespace and hyphens', () => {
      assert(findForbiddenTerms('Prevent SSRF in HTTP provider').includes('SSRF'));
      assert(findForbiddenTerms('fix: SSRF').includes('SSRF'));
      assert(findForbiddenTerms('Mitigate stored XSS in log view').includes('XSS'));
      assert(findForbiddenTerms('Add CSRF token validation').includes('CSRF'));
      assert(findForbiddenTerms('Prevent SQL injection in search filter').includes('SQL injection'));
      assert(findForbiddenTerms('Mitigate SQL-injection in query filter').includes('SQL injection'));
      assert(findForbiddenTerms('Fix path traversal in file download').includes('path traversal'));
      assert(findForbiddenTerms('Prevent path-traversal in file handler').includes('path traversal'));
      assert(findForbiddenTerms('Prevent remote code execution in worker').includes('remote code execution'));
      assert(findForbiddenTerms('Close RCE vector in serializer').includes('RCE'));
      assert(findForbiddenTerms('Fix remote-code-execution vulnerability').includes('remote code execution'));
      assert(findForbiddenTerms('fix: Remote-Code-Execution bug').includes('remote code execution'));
      assert(findForbiddenTerms('Fix privilege escalation in role mapper').includes('privilege escalation'));
      assert(findForbiddenTerms('Prevent privilege-escalation bug').includes('privilege escalation'));
      assert(findForbiddenTerms('Fix auth bypass in REST API').includes('auth bypass'));
      assert(findForbiddenTerms('Mitigate auth-bypass vulnerability').includes('auth bypass'));
      assert(findForbiddenTerms('auth_bypass').includes('auth bypass'));
      assert(findForbiddenTerms('Buffer overflow in memory reader').includes('buffer overflow'));
      assert(findForbiddenTerms('Use-after-free in parser loop').includes('use-after-free'));
    });

    test('returns multiple matched terms uniquely', () => {
      const terms = findForbiddenTerms('Fix CVE-2026-9999: critical SSRF vulnerability allowing auth-bypass');
      assert(terms.includes('CVE id'));
      assert(terms.includes('SSRF'));
      assert(terms.includes('vulnerability'));
      assert(terms.includes('auth bypass'));
    });
  });

  describe('parseProjectManifest & resolveProjectConfig', () => {
    test('extracts tracker_repo and upstream_repo from markdown tables', () => {
      const sample = `
# Project Manifest
| Key | Value | Purpose |
|---|---|---|
| \`tracker_repo\` | \`airflow-s/airflow-s\` | Private security tracker |
| \`upstream_repo\` | \`apache/airflow\` | Public codebase where fixes land |
`;
      const parsed = parseProjectManifest(sample);
      assertStrictEqual(parsed.trackerRepo, 'airflow-s/airflow-s');
      assertStrictEqual(parsed.upstreamRepo, 'apache/airflow');
    });

    test('extracts tracker_repo and upstream_repo from yaml format', () => {
      const sample = `
tracker_repo: kafka-s/kafka-s
upstream_repo: apache/kafka
`;
      const parsed = parseProjectManifest(sample);
      assertStrictEqual(parsed.trackerRepo, 'kafka-s/kafka-s');
      assertStrictEqual(parsed.upstreamRepo, 'apache/kafka');
    });

    test('ignores TODO placeholders in project.md template', () => {
      const sample = `
| tracker_repo | TODO: e.g. foo-s/foo-s |
| upstream_repo | TODO: e.g. apache/foo |
`;
      const parsed = parseProjectManifest(sample);
      assertStrictEqual(parsed.trackerRepo, undefined);
      assertStrictEqual(parsed.upstreamRepo, undefined);
    });

    test('ignores "not used" descriptions and extracts clean slugs with annotations', () => {
      const sample = `
| tracker_repo | not used — Apache Magpie has no private security tracker; reports follow the ASF default process via security@apache.org |
| upstream_repo | apache/magpie (derived from the upstream git remote) |
`;
      const parsed = parseProjectManifest(sample);
      assertStrictEqual(parsed.trackerRepo, undefined);
      assertStrictEqual(parsed.upstreamRepo, 'apache/magpie');
    });

    test('reads an upstream_repo URL, host prefix or `.git` as the plain slug only for owner/name on github.com', () => {
      for (const [value, slug] of [
        ['org/proj.git', 'org/proj'],
        ['github.com/org/proj', 'org/proj'],
        ['https://github.com/org/proj', 'org/proj'],
        ['https://user@github.com/org/proj.git/', 'org/proj'],
        ['git@github.com:org/proj.git', 'org/proj'],
        ['ssh://git@github.com/org/proj', 'org/proj'],
        ['git://github.com/org/proj', 'org/proj'],
        ['https://github.com:443/org/proj', 'org/proj'],
        ['github.com:org/proj', 'org/proj'],
        ['org/proj?tab=readme#top', 'org/proj'],
        ['org/proj (the upstream)', 'org/proj'],
        // Another host: the hook cannot tell which repository gh would reach, so it keeps the host.
        ['ghe.example.com/org/proj', 'ghe.example.com/org/proj'],
        ['https://gitlab.com/org/proj.git', 'gitlab.com/org/proj'],
        ['www.github.com/org/proj', 'www.github.com/org/proj'],
        ['https://ghe.example.com:8443/org/proj', 'ghe.example.com/org/proj'],
        // After a scheme or an scp-like prefix the next segment is the host, dotted or not.
        ['https://gitserver/org/proj', 'gitserver/org/proj'],
        ['git@gitserver:org/proj.git', 'gitserver/org/proj'],
        ['gitserver:org/proj', 'gitserver/org/proj'],
        // Without a scheme a dotted first segment is a host, whatever follows it.
        ['ghe.example.com/proj', 'ghe.example.com/proj'],
        ['my.org/proj', 'my.org/proj'],
        ['github.com/org', 'github.com/org'],
        ['https://github.com/org', 'github.com/org'],
        ['https://ghe.example.com/proj', 'ghe.example.com/proj'],
        ['git@ghe.example.com:proj', 'ghe.example.com/proj'],
        ['ghe.example.com:proj.git', 'ghe.example.com/proj'],
        ['git@github.com:proj', 'github.com/proj'],
        // A host without a dot before a single segment would read as a plain owner/name.
        ['https://gitserver/proj', undefined],
        ['http://localhost:8080/proj', undefined],
        ['ssh://git@gitserver/proj', undefined],
        ['git@gitserver:proj/', undefined],
        ['gitserver:proj.git', undefined],
        ['git@gitserver:proj', undefined],
        ['foo:bar', undefined],
        // Not exactly owner/name: kept whole.
        ['github.com/org/proj/issues/5', 'github.com/org/proj/issues/5'],
        ['org/proj/tree/main', 'org/proj/tree/main'],
        ['org/prøj', 'org/prøj'],
        // No repository at all.
        ['org//proj', undefined],
        // The first word has no slash, even when a later one does.
        ['see org/proj', undefined],
        ['TBD (org/proj)', undefined],
        ['see: org/proj', undefined],
        ['TBD', undefined],
        ['none', undefined],
        ['https:', undefined],
        ['org/.git', undefined],
        ['file:///home/x/org/proj', undefined],
        ['/home/x/org/proj', undefined],
      ]) {
        const parsed = parseProjectManifest(`| \`upstream_repo\` | \`${value}\` |\n`).upstreamRepo;
        assertStrictEqual(parsed, slug, value);
        // Only the plain owner/name forms are ever looked up.
        if (parsed !== undefined) assertStrictEqual(isPlainSlug(parsed), parsed === 'org/proj', value);
      }
    });

    test('resolveProjectConfig probes in precedence order, parent dirs included', async () => {
      const mockFiles: Record<string, string> = {
        '.apache-magpie-overrides/project.md': '| tracker_repo | overrides-s/tracker |\n| upstream_repo | apache/overrides |',
      };

      const resolved = await resolveProjectConfig(async (p) => mockFiles[p]);
      assertStrictEqual(resolved.trackerRepo, 'overrides-s/tracker');
      assertStrictEqual(resolved.upstreamRepo, 'apache/overrides');

      const siblingFiles: Record<string, string> = {
        '../.apache-magpie-local/project.md': '| tracker_repo | tracker-s/tracker-s |\n| upstream_repo | apache/upstream |',
      };
      const siblingResolved = await resolveProjectConfig(async (p) => siblingFiles[p]);
      assertStrictEqual(siblingResolved.trackerRepo, 'tracker-s/tracker-s');
    });
  });

  describe('splitShellCommands', () => {
    test('splits on semicolons, conditional operators, pipes, and newlines', () => {
      const raw = 'git status; git commit -m "Clean"\ngh pr create -t "Title" && git tag v1.0 || exit 1';
      const parts = splitShellCommands(raw);
      assertDeepStrictEqual(parts, [
        'git status',
        'git commit -m "Clean"',
        'gh pr create -t "Title"',
        'git tag v1.0',
        'exit 1',
      ]);
    });

    test('preserves semicolons and newlines inside quoted strings', () => {
      const raw = 'git commit -m "Header line; second part\nThird line" ; git push';
      const parts = splitShellCommands(raw);
      assertStrictEqual(parts.length, 2);
      assertStrictEqual(parts[0], 'git commit -m "Header line; second part\nThird line"');
      assertStrictEqual(parts[1], 'git push');
    });
  });

  describe('resolvePath', () => {
    test('resolves relative path against git -C directory without node:path', () => {
      assertStrictEqual(resolvePath('/path/to/upstream', 'msg.txt'), '/path/to/upstream/msg.txt');
      assertStrictEqual(resolvePath('/path/to/upstream/', 'msg.txt'), '/path/to/upstream/msg.txt');
      assertStrictEqual(resolvePath('/path/to/upstream', './msg.txt'), '/path/to/upstream/msg.txt');
      assertStrictEqual(resolvePath('/path/to/upstream', '"msg.txt"'), '/path/to/upstream/msg.txt');
      assertStrictEqual(resolvePath('/path/to/upstream', '/abs/msg.txt'), '/abs/msg.txt');
      assertStrictEqual(resolvePath(undefined, 'msg.txt'), 'msg.txt');
    });
  });

  describe('parseSubcommand', () => {
    test('identifies git commit with -m and combined flags', () => {
      const parsed = parseSubcommand('git commit -m "Fix asset graph view"');
      assertStrictEqual(parsed.isPublicSurfaceCommand, true);
      assertStrictEqual(parsed.commandType, 'git commit');
      assertDeepStrictEqual(parsed.extractedTexts, ['Fix asset graph view']);

      const am = parseSubcommand('git commit -am "Fix view"');
      assertDeepStrictEqual(am.extractedTexts, ['Fix view']);

      const sam = parseSubcommand('git commit -sam "Signed and added"');
      assertDeepStrictEqual(sam.extractedTexts, ['Signed and added']);
    });

    test('identifies attached short options without whitespace (-m"...", -m\'...\', -mval, -Fpath)', () => {
      const attachedM = parseSubcommand('git commit -m"Fix view"');
      assertDeepStrictEqual(attachedM.extractedTexts, ['Fix view']);

      const attachedSingleM = parseSubcommand("git commit -m'Fix view'");
      assertDeepStrictEqual(attachedSingleM.extractedTexts, ['Fix view']);

      const attachedBareM = parseSubcommand('git commit -mFixView');
      assertDeepStrictEqual(attachedBareM.extractedTexts, ['FixView']);

      const attachedF = parseSubcommand('git commit -Fmsg.txt');
      assertDeepStrictEqual(attachedF.referencedFiles, ['msg.txt']);

      const attachedT = parseSubcommand('gh pr create -t"Title" -b"Body"');
      assert(attachedT.extractedTexts.includes('Title'));
      assert(attachedT.extractedTexts.includes('Body'));
    });

    test('identifies git tag with annotated message or file', () => {
      const tagM = parseSubcommand('git tag -a v1.0.0 -m "Release v1.0.0"');
      assertStrictEqual(tagM.isPublicSurfaceCommand, true);
      assertStrictEqual(tagM.commandType, 'git tag');
      assert(tagM.extractedTexts.includes('v1.0.0'));
      assert(tagM.extractedTexts.includes('Release v1.0.0'));

      const tagF = parseSubcommand('git tag -F tag-notes.txt v1.0.0');
      assertStrictEqual(tagF.isPublicSurfaceCommand, true);
      assert(tagF.extractedTexts.includes('v1.0.0'));
      assertDeepStrictEqual(tagF.referencedFiles, ['tag-notes.txt']);

      // Lightweight tag creation scans the tag name for forbidden disclosure terms
      const bareTag = parseSubcommand('git tag v1.0.0');
      assertStrictEqual(bareTag.isPublicSurfaceCommand, true);
      assertDeepStrictEqual(bareTag.extractedTexts, ['v1.0.0']);
    });

    test('identifies gh pr edit and gh pr review', () => {
      const edit = parseSubcommand('gh pr edit 123 --title "New Title" --body "New Body"');
      assertStrictEqual(edit.isPublicSurfaceCommand, true);
      assertStrictEqual(edit.commandType, 'gh pr edit');
      assert(edit.extractedTexts.includes('New Title'));
      assert(edit.extractedTexts.includes('New Body'));

      const review = parseSubcommand('gh pr review 123 --body "Approved changes"');
      assertStrictEqual(review.isPublicSurfaceCommand, true);
      assertStrictEqual(review.commandType, 'gh pr review');
      assertDeepStrictEqual(review.extractedTexts, ['Approved changes']);
    });

    test('identifies gh issue comment', () => {
      const comment = parseSubcommand('gh issue comment 456 --body "Under investigation"');
      assertStrictEqual(comment.isPublicSurfaceCommand, true);
      assertStrictEqual(comment.commandType, 'gh issue comment');
      assertDeepStrictEqual(comment.extractedTexts, ['Under investigation']);
    });

    test('identifies gh api comment creation with -f body=... and quoted key-value pairs', () => {
      const apiCmd = parseSubcommand('gh api repos/apache/airflow/issues/1/comments -f body="Fixed problem"');
      assertStrictEqual(apiCmd.isPublicSurfaceCommand, true);
      assertStrictEqual(apiCmd.commandType, 'gh api');
      assertStrictEqual(apiCmd.targetRepo, 'apache/airflow');
      assertDeepStrictEqual(apiCmd.extractedTexts, ['Fixed problem']);

      const apiQuotedPair = parseSubcommand('gh api repos/apache/airflow/issues/1/comments -f "body=Fixed problem"');
      assertDeepStrictEqual(apiQuotedPair.extractedTexts, ['Fixed problem']);

      const apiField = parseSubcommand('gh api repos/apache/airflow/issues/1/comments --field "body=Fixed problem"');
      assertDeepStrictEqual(apiField.extractedTexts, ['Fixed problem']);

      const apiRawField = parseSubcommand("gh api repos/apache/airflow/issues/1/comments --raw-field 'body=Fixed problem'");
      assertDeepStrictEqual(apiRawField.extractedTexts, ['Fixed problem']);
    });

    test('extracts git -C directory and -R target repo', () => {
      const parsed = parseSubcommand('git -C /home/repo commit -m "Fix"');
      assertStrictEqual(parsed.gitCwd, '/home/repo');

      const ghParsed = parseSubcommand('gh pr create -R apache/airflow -t "T" -b "B"');
      assertStrictEqual(ghParsed.targetRepo, 'apache/airflow');
    });

    test('detects dynamic inputs (heredoc, command substitution, variables, stdin pipe, process substitution)', () => {
      assertStrictEqual(parseSubcommand("git commit -F - << 'EOF'\nEOF").hasDynamicInput, true);
      assertStrictEqual(parseSubcommand('git commit -m "$(cat msg.txt)"').hasDynamicInput, true);
      assertStrictEqual(parseSubcommand('git commit -m "`echo test`"').hasDynamicInput, true);
      assertStrictEqual(parseSubcommand('git commit -m "$COMMIT_MSG"').hasDynamicInput, true);
      assertStrictEqual(parseSubcommand('git commit -F -').hasDynamicInput, true);
      assertStrictEqual(parseSubcommand('git commit -F <(echo test)').hasDynamicInput, true);
    });
  });

  describe('evaluatePublicSurfaceCommand', () => {
    // Command-to-decision checks live in public-surface-corpus.ts. These check what a case cannot state:
    // the reason text, a session-root fallback.
    const defaultProject = {
      trackerRepo: 'airflow-s/airflow-s',
      upstreamRepo: 'apache/airflow',
    };

    describe('framework identifiers rely only on a trustworthy repository context', () => {
      const magpieProject = { upstreamRepo: 'apache/magpie' };
      const configs: Record<string, string> = {
        '/home/user/magpie/.git/config': '[remote "origin"]\nurl = https://github.com/apache/magpie.git\n',
      };
      const inMagpie = { projectConfig: magpieProject, cwd: '/home/user/magpie', readFile: async (p: string) => configs[p] };

      test('a session-root fallback does not count as the framework', async () => {
        const res = await evaluatePublicSurfaceCommand('git commit -m "fix(cve-allocate): grant amend"', {
          ...inMagpie,
          isSessionRootFallback: true,
        });
        assertStrictEqual(res.blocked, true);
      });
    });

    test('blocks git commit containing CVE reference', async () => {
      const res = await evaluatePublicSurfaceCommand('git commit -m "Fix CVE-2026-1234 in webserver"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
      assert(res.reason?.includes('Apache Magpie Security Guard'));
      assert(res.reason?.includes('Confidentiality Rule'));
    });

    test('fails closed if referenced message file cannot be read', async () => {
      const res = await evaluatePublicSurfaceCommand('git commit -F missing.txt', {
        projectConfig: defaultProject,
        readFile: async () => null,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('Referenced message file cannot be read') || res.reason?.includes('could not be read'));
      assert(res.reason?.includes('missing.txt'));
    });

    test('a block on a variable in the message says why', async () => {
      const varCmd = await evaluatePublicSurfaceCommand('git commit -m "$COMMIT_MSG"', {
        projectConfig: defaultProject,
      });
      assert(varCmd.reason?.includes('indeterminate dynamic input'));
    });

    describe('repository targeting: only a simple gh command is exempt or skipped', () => {
      // The corpus holds the decisions for these commands; these tests pin how they parse.
      const body = '-t "Fix CVE-2026-1234" -b "notes"';

      test('plain tracker and unrelated-repository commands are simple', () => {
        for (const cmd of [
          'gh issue comment 5 -R airflow-s/airflow-s -b "CVE-2026-1234 SSRF"',
          `gh pr create -R airflow-s/airflow-s ${body}`,
          `gh pr create --repo=airflow-s/airflow-s -H fix -B main --label bug --draft ${body}`,
          `gh pr create --repo apache/airflow-site ${body}`,
          `gh issue create -R someone/docs ${body}`,
          `gh -R airflow-s/airflow-s pr create ${body}`,
          `gh pr -R airflow-s/airflow-s create ${body}`,
        ]) {
          assertStrictEqual(parseSubcommand(cmd).ghSimple, true, cmd);
        }
      });

      test('a verb hidden behind another flag is still a public surface', () => {
        const cmd = 'gh pr -R apache/airflow --body "CVE-2026-1234" comment 7';
        assertStrictEqual(parseSubcommand(cmd).isPublicSurfaceCommand, true);
      });

      test('a repository flag inside a quoted value names no target', () => {
        assertStrictEqual(parseSubcommand('gh pr create --title x --body "-Rairflow-s/airflow-s"').targetRepo, undefined);
      });

      test('a brace expansion counts only outside quotes', () => {
        assertStrictEqual(hasUnquotedBraceExpansion('gh pr create -R {airflow-s,apache}/airflow'), true);
        assertStrictEqual(hasUnquotedBraceExpansion('gh pr create -t "x {a,b}" -b \'{c,d}\''), false);
      });

      test('quoted ? [x] {} keep a tracker command simple', () => {
        for (const cmd of [
          'gh issue comment 5 -R airflow-s/airflow-s -b "CVE-2026-1234: see [x] done? {ok}"',
          "gh issue comment 5 -R airflow-s/airflow-s -b 'CVE-2026-1234: see [x] done? {a,b} $HOME'",
        ]) {
          assertStrictEqual(parseSubcommand(cmd).ghSimple, true, cmd);
        }
        assertStrictEqual(shellActiveText(`a "b $c [d]" 'e $f' $'g' h`), 'a $  $ h');
      });

      test('a positional holding / together with a repository flag is not simple', () => {
        for (const sel of [
          'https://github.com/airflow-s/airflow-s/pull/7',
          'https://github.com/apache/airflow/pull/7/',
          'https://ghe.example.com/apache/airflow/pull/7',
          'http://github.com/apache/airflow/pull/7?x=1#y',
          'apache/airflow#7',
          'apache/airflow',
        ]) {
          const cmd = `gh pr comment ${sel} -R airflow-s/airflow-s -b "CVE-2026-1234"`;
          assertStrictEqual(parseSubcommand(cmd).ghSimple, false, sel);
        }
      });

      test('a selector positional is not simple even without a repository flag', () => {
        for (const sel of [
          'https://github.com/airflow-s/airflow-s/pull/7/',
          'https://ghe.example.com/apache/airflow/pull/7',
          'http://github.com/airflow-s/airflow-s/pull/7?x=1',
          'apache/airflow#7',
          'airflow-s/airflow-s#7',
        ]) {
          assertStrictEqual(parseSubcommand(`gh pr comment ${sel} -b "CVE-2026-1234"`).ghSimple, false, sel);
        }
        // Two URLs are not simple.
        const trackerUrl = 'gh pr comment https://github.com/airflow-s/airflow-s/pull/7 -b "CVE-2026-1234"';
        assertStrictEqual(parseSubcommand(`${trackerUrl} https://github.com/apache/airflow/pull/8`).ghSimple, false);
      });

      test('a gh command naming no repository in the tracker checkout is told to name the tracker', async () => {
        const trackerGitConfig = '[remote "origin"]\n\turl = https://github.com/airflow-s/airflow-s.git\n';
        const res = await evaluatePublicSurfaceCommand('gh pr comment 7 -b "CVE-2026-1234"', {
          projectConfig: defaultProject,
          cwd: '/work/tracker',
          readFile: async (p: string) => (p === '/work/tracker/.git/config' ? trackerGitConfig : null),
          ...verified(undefined, undefined, '/work/tracker', ['airflow-s/airflow-s']),
        });
        assertStrictEqual(res.blocked, true);
        assert(res.reason?.includes('--repo airflow-s/airflow-s'), res.reason);
      });

      test('--hostname makes a command not simple', () => {
        const cmd = `gh pr create -R airflow-s/airflow-s --hostname ghe.example.com ${body}`;
        assertStrictEqual(parseSubcommand(cmd).ghSimple, false);
      });

      test('readGhTarget and hoistGhRepositoryFlags', () => {
        assertStrictEqual(
          JSON.stringify(hoistGhRepositoryFlags(['gh', '-R', 'a/b', 'pr', '--repo=c/d', 'create', '-t', 'x'], 0)),
          JSON.stringify(['gh', 'pr', 'create', '-R', 'a/b', '--repo=c/d', '-t', 'x'])
        );
        const simple = readGhTarget(['gh', 'pr', 'create', '-R', 'A/B', '-t', '-Rx/y'], 0, 'gh pr create -R A/B -t -Rx/y');
        assertStrictEqual(JSON.stringify(simple), JSON.stringify({ repo: 'a/b', simple: true, verbKnown: true }));
        assertStrictEqual(readGhTarget(['gh', 'pr', '--body', 'x', 'comment'], 0, '').verbKnown, false);
      });
    });

    test('dynamic input fail-closed reason mentions -F <file> guidance', async () => {
      const dynamicCmd = 'git commit -m "$(cat /tmp/msg.txt)"';
      const res = await evaluatePublicSurfaceCommand(dynamicCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('-F <file>'));
    });

    test('blocking reason does NOT instruct agent how to bypass; tells to ask maintainer', async () => {
      const res = await evaluatePublicSurfaceCommand('git commit -m "Fix CVE-2026-1234"', {
        projectConfig: defaultProject,
      });
      assert(res.reason?.includes('consult an Apache Magpie security-team maintainer to review and set the environment bypass'));
      assert(!res.reason?.includes('MAGPIE_ALLOW_EMBARGO_TERMS'));
      assert(!res.reason?.includes('--allow-embargo-terms'));
    });
  });

  describe('CLI parser & scoping enhancements (PR #1676 review #3)', () => {
    test('extracts target repo from PR and issue URLs', async () => {
      const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
      const res1 = await evaluatePublicSurfaceCommand(
        'gh pr comment https://github.com/apache/airflow/pull/1 -b "Fix CVE-2026-1234 SSRF"',
        { readFile: async () => mockProject }
      );
      assertStrictEqual(res1.blocked, true);
      assert(res1.reason?.includes('CVE id'));
    });

    test('extracts target repo from leading GH_REPO= environment variable', async () => {
      const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
      const res = await evaluatePublicSurfaceCommand(
        'GH_REPO=apache/airflow gh pr comment 1 -b "Fix CVE-2026-1234 SSRF"',
        { readFile: async () => mockProject }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('SSRF'));
    });

    test('inspects referenced file in gh pr review --body-file', async () => {
      const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
      const res = await evaluatePublicSurfaceCommand(
        'gh pr review 1 -R apache/airflow --comment --body-file /path/to/review.md',
        {
          readFile: async (p: string) => {
            if (p.includes('project.md')) return mockProject;
            if (p.includes('review.md')) return 'Patch addresses CVE-2026-9999';
            return null;
          },
        }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('CVE id'));
    });
  });

  describe('Claude Code hook integration (register)', () => {
    const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
    const mockUserMd = `
| Key | Value |
| environment.upstream_clone | /home/dev/upstream-airflow |
`;
    const mockGitConfig = `
[remote "origin"]
  url = https://github.com/apache/airflow.git
`;

    test('registers hook with Bash tool filter', async () => {
      let registeredFilter: any = null;
      let registeredHook: any = null;
      const on = (event: string, filterOrHandler: any, handler?: any) => {
        if (event === 'tool.call') {
          if (typeof filterOrHandler === 'function') {
            registeredHook = filterOrHandler;
          } else {
            registeredFilter = filterOrHandler;
            registeredHook = handler;
          }
        }
      };

      register(on);
      assert(registeredHook, 'tool.call hook must be registered');
      assertStrictEqual(registeredFilter?.tool, 'Bash');
    });

    test('intercepts Bash tool call, allows clean neutral commands, and passes through', async ($: any, on: any) => {
      on('fs.read', () => ({ value: null }));
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({ tool: 'Bash', command: 'git commit -m "Fix asset graph view"' });
      assert(res?.result && res.result.stdout === 'executed', `Expected pass: ${JSON.stringify(res)}`);
    });

    test('intercepts and blocks leaking Bash tool call returning deny', async ($: any, on: any) => {
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p.endsWith('project.md')) return { value: mockProject };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({
        tool: 'Bash',
        command: 'gh pr create -R apache/airflow -t "Fix CVE-2026-1111: SSRF vulnerability"',
      });
      assert(res?.deny, 'Deny explanation must be returned');
      assert(res.deny.includes('Apache Magpie Security Guard'));
      assert(res.deny.includes('CVE id'));
      assert(res.deny.includes('SSRF'));
    });

    test('honors MAGPIE_ALLOW_EMBARGO_TERMS=1 via $.env.get in register()', async ($: any, on: any) => {
      on('fs.read', () => ({ value: null }));
      on('env.get', (_: any, e: any) => {
        if (e.name === 'MAGPIE_ALLOW_EMBARGO_TERMS') return { value: '1' };
        return { value: undefined };
      });
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({
        tool: 'Bash',
        command: 'gh pr create -R apache/airflow -t "fix(generate-cve-json): handle CVE fields"',
      });
      assert(res?.result && res.result.stdout === 'executed', `Expected pass with bypass: ${JSON.stringify(res)}`);
    });

    test('register() blocks leaking command in upstream clone resolved via user.md without project.md', async ($: any, on: any) => {
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p.endsWith('user.md')) return { value: mockUserMd };
        if (p.includes('/home/dev/upstream-airflow/.git/config')) return { value: mockGitConfig };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({
        tool: 'Bash',
        command: 'git -C /home/dev/upstream-airflow commit -m "Fix CVE-2026-1234 SSRF"',
      });
      assert(res?.deny, 'Deny must be returned');
      assert(res.deny.includes('CVE id'));
      assert(res.deny.includes('SSRF'));
    });

    test('intercepts bare git commit in upstream clone seeded from $.session.root() or e.cwd', async ($: any, on: any) => {
      on('session.root', () => ({ value: '/home/dev/upstream-airflow' }));
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p.endsWith('user.md')) return { value: mockUserMd };
        if (p.includes('/home/dev/upstream-airflow/.git/config')) return { value: mockGitConfig };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({
        tool: 'Bash',
        cwd: '/home/dev/upstream-airflow',
        command: 'git commit -m "Fix CVE-2026-1234 SSRF"',
      });
      assert(res?.deny, 'Deny explanation must be returned');
      assert(res.deny.includes('CVE id'));
      assert(res.deny.includes('SSRF'));
    });

    test('intercepts bare git commit when only $.session.root() is provided (e.cwd undefined)', async ($: any, on: any) => {
      on('session.root', () => ({ value: '/home/dev/upstream-airflow' }));
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p.endsWith('user.md')) return { value: mockUserMd };
        if (p.includes('/home/dev/upstream-airflow/.git/config')) return { value: mockGitConfig };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({
        tool: 'Bash',
        command: 'git commit -m "Fix CVE-2026-1234 SSRF"',
      });
      assert(res?.deny, 'Deny explanation must be returned');
      assert(res.deny.includes('CVE id'));
      assert(res.deny.includes('SSRF'));
    });

    test('allows bare git commit on private tracker repo when event provides explicit tracker cwd and GitHub confirms the tracker', async ($: any, on: any) => {
      const mockProjectMd = 'tracker_repo: apache/airflow-security\nupstream_repo: apache/airflow\n';
      const mockTrackerConfig = '\n[remote "origin"]\n  url = https://github.com/apache/airflow-security.git\n';
      answerLookups(
        on,
        verifiedAnswers('apache/airflow-security', 'apache/airflow', '/home/dev/tracker', ['apache/airflow-security'])
      );

      on('session.root', () => ({ value: '/home/dev/tracker' }));
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p.endsWith('project.md')) return { value: mockProjectMd };
        if (p.includes('/home/dev/tracker/.git/config') || p === '.git/config') return { value: mockTrackerConfig };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({
        tool: 'Bash',
        cwd: '/home/dev/tracker',
        command: 'git commit -m "Fix CVE-2026-1234 SSRF in private tracker"',
      });
      assert(res?.result && res.result.stdout === 'executed', `Expected pass on explicit tracker cwd: ${JSON.stringify(res)}`);
    });

    test('denies bare git commit with CVE on tracker repo under session-root fallback', async ($: any, on: any) => {
      const mockProjectMd = 'tracker_repo: apache/airflow-security\nupstream_repo: apache/airflow\n';
      const mockTrackerConfig = '\n[remote "origin"]\n  url = https://github.com/apache/airflow-security.git\n';

      on('session.root', () => ({ value: '/home/dev/tracker' }));
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p.endsWith('project.md')) return { value: mockProjectMd };
        if (p.includes('/home/dev/tracker/.git/config') || p === '.git/config') return { value: mockTrackerConfig };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      // Under session root fallback (no event cwd), tracker exemption is disabled
      const fallbackRes = await $.tool.call({
        tool: 'Bash',
        command: 'git commit -m "Fix CVE-2026-1234 SSRF in private tracker"',
      });
      assert(typeof fallbackRes?.deny === 'string', 'must deny when session root fallback encounters CVE');
    });

    test('passes non-string command through to next() unchanged', async ($: any, on: any) => {
      on('fs.read', () => ({ value: null }));
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));

      const res = await $.tool.call({ tool: 'Bash', command: 12345 });
      assert(res?.result && res.result.stdout === 'executed', `Expected pass: ${JSON.stringify(res)}`);
    });
  });

  describe('Review #6 hardening & fail-closed defaults', () => {
    const config = {
      trackerRepo: 'airflow-s/airflow-s',
      upstreamRepo: 'apache/airflow',
      upstreamClonePath: '/home/user/upstream',
    };

    const upstreamGitConfig = '[remote "origin"]\nurl = https://github.com/apache/airflow.git';

    test('wrapped git/gh command gives specific wrapped-command blocking message', async () => {
      const cmd = 'sudo git commit -m "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('sudo') || res.reason?.includes('wrapped'));
    });

    // 10. Accidental-leak framing in blocking reason
    test('blocking reason includes accidental-leak non-perimeter framing', async () => {
      const cmd = 'git commit -m "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('guard against accidental public disclosure'));
    });
  });

  describe('Review #8 maintainer feedback & edge-case hardening', () => {
    const config = {
      trackerRepo: 'apache/magpie-tracker',
      upstreamRepo: 'apache/airflow',
      upstreamClonePath: '/home/dev/upstream',
    };

    const mockReadFile = async (p: string) => {
      if (p.includes('/tracker/.git/config') || p === '.git/config') {
        return '[remote "origin"]\nurl = https://github.com/apache/magpie-tracker.git\n';
      }
      if (p.includes('/upstream/.git/config')) {
        return '[remote "origin"]\nurl = https://github.com/apache/airflow.git\n';
      }
      return null;
    };

    // 1. Blocking #1: Session root fallback disables tracker exemption and runs term scan
    test('1. session root fallback bare commit runs term scan and blocks on CVE', async () => {
      const cmd = 'git commit -m "Fix CVE-2026-1111 in auth module"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/tracker',
        isSessionRootFallback: true,
        projectConfig: config,
        readFile: mockReadFile,
        ...verified('apache/magpie-tracker', 'apache/airflow'),
      });
      assertStrictEqual(res.blocked, true, 'Fallback session root must NOT exempt tracker remote from term scan');
      assert(res.matchedTerms.includes('CVE id') || res.matchedTerms.includes('CVE'));

      // Neutral commit passes term scan even under session root fallback
      const neutral = await evaluatePublicSurfaceCommand('git commit -m "Refactor auth module"', {
        cwd: '/tracker',
        isSessionRootFallback: true,
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(neutral.blocked, false, 'Neutral commit under fallback session root must pass term scan');
    });

    // 6. Edge Case #6: resolveProjectConfig reads user.md upstreamClonePath even when project.md defines both repos
    test('6. resolveProjectConfig reads user.md upstream_clone when project.md defines both repos', async () => {
      const mockConfigStore: Record<string, string> = {
        '.apache-magpie-overrides/project.md': '| tracker_repo | apache/magpie-tracker |\n| upstream_repo | apache/airflow |',
        '/home/user/.config/apache-magpie/user.md': '| upstream_clone | /home/user/workspace/airflow |',
      };
      const resolved = await resolveProjectConfig(
        async (p) => mockConfigStore[p],
        '/home/user/workspace/tracker',
        { HOME: '/home/user' }
      );
      assertStrictEqual(resolved.trackerRepo, 'apache/magpie-tracker');
      assertStrictEqual(resolved.upstreamRepo, 'apache/airflow');
      assertStrictEqual(resolved.upstreamClonePath, '/home/user/workspace/airflow');
    });

    // 7. Edge Case #7: inspectDirectoryRemote reads commondir config for linked worktrees
    test('7. inspectDirectoryRemote reads remotes from worktree common dir config', async () => {
      const worktreeFs: Record<string, string> = {
        '/worktree/branch-fix/.git': 'gitdir: /repo/main/.git/worktrees/branch-fix',
        '/repo/main/.git/worktrees/branch-fix/config': '[core]\n\tbare = false\n',
        '/repo/main/.git/config': '[remote "origin"]\n\turl = https://github.com/apache/airflow.git\n',
      };
      const res = await inspectDirectoryRemote(
        '/worktree/branch-fix',
        { upstreamRepo: 'apache/airflow' },
        async (p) => worktreeFs[p]
      );
      assertStrictEqual(res.determined, true, 'Must resolve remote from worktree common dir config');
      assertStrictEqual(res.isUpstream, true, 'Must detect upstream repository in worktree');
    });

    // 10. Nit #10: Shared helpers verify clustered flags and message/body flags
    test('10. shared helpers parse attached and clustered message and body flags', () => {
      // commit clustered -sam
      const sam = parseSubcommand('git commit -sam "Signed commit"');
      assertDeepStrictEqual(sam.extractedTexts, ['Signed commit']);

      // pr merge attached -b
      const prMerge = parseSubcommand('gh pr merge 123 --subject "Subject" -b"Attached body"');
      assert(prMerge.extractedTexts.includes('Subject'));
      assert(prMerge.extractedTexts.includes('Attached body'));

      // issue create attached -t and -b
      const iss = parseSubcommand('gh issue create -t"Title" -b"Body"');
      assert(iss.extractedTexts.includes('Title'));
      assert(iss.extractedTexts.includes('Body'));
    });
  });

  describe('register() with no cwd in the event (session-root fallback)', () => {
    const trackerProject = '\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n';
    const trackerGitConfig = '\n[remote "origin"]\n  url = https://github.com/airflow-s/airflow-s.git\n';

    function setupTrackerEnv(on: any): void {
      on('session.root', () => ({ value: '/home/dev/airflow-s' }));
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p === '/home/dev/airflow-s/.apache-magpie-overrides/project.md') return { value: trackerProject };
        if (p === '/home/dev/airflow-s/.git/config') return { value: trackerGitConfig };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));
      answerLookups(on, verifiedAnswers(undefined, undefined, '/home/dev/airflow-s', ['airflow-s/airflow-s']));
    }

    test('a bare tracker comment with a CVE id is blocked and told to name the tracker', async ($: any, on: any) => {
      setupTrackerEnv(on);
      const res = await $.tool.call({ tool: 'Bash', command: 'gh issue comment 12 -b "Allocated CVE-2026-1234"' });
      assert(res?.deny && res.deny.includes('--repo airflow-s/airflow-s'), `Expected deny to name tracker: ${JSON.stringify(res)}`);
    });

    test('the same comment with an explicit tracker --repo passes', async ($: any, on: any) => {
      setupTrackerEnv(on);
      const res = await $.tool.call({
        tool: 'Bash',
        command: 'gh issue comment 12 --repo airflow-s/airflow-s -b "Allocated CVE-2026-1234"',
      });
      assert(res?.result && res.result.stdout === 'executed', `Expected tool call to execute: ${JSON.stringify(res)}`);
    });

    test('a bare tracker git commit is blocked without --repo advice when only the root is known', async ($: any, on: any) => {
      setupTrackerEnv(on);
      const res = await $.tool.call({ tool: 'Bash', command: 'git commit -m "Allocated CVE-2026-1234"' });
      assert(typeof res?.deny === 'string', `Expected deny: ${JSON.stringify(res)}`);
      assert(!res.deny.includes('--repo'), `git block must not suggest --repo: ${res.deny}`);
    });
  });

  describe('register() reads the current directory from $.session.cwd()', () => {
    const trackerProject = '\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n';
    const trackerGitConfig = '\n[remote "origin"]\n  url = https://github.com/airflow-s/airflow-s.git\n';
    const upstreamGitConfig = '\n[remote "origin"]\n  url = https://github.com/apache/airflow.git\n';
    const msgFile = '/home/dev/msg.txt';

    // Session root is always the tracker checkout; $.session.cwd() says where the shell is now.
    function setupEnv(on: any, currentDir: string): void {
      on('session.root', () => ({ value: '/home/dev/airflow-s' }));
      on('session.cwd', () => ({ value: currentDir }));
      on('fs.read', (_: any, e: any) => {
        const p = (e.path || '').replace(/\\/g, '/');
        if (p.endsWith('/.apache-magpie-overrides/project.md')) return { value: trackerProject };
        if (p === '/home/dev/airflow-s/.git/config') return { value: trackerGitConfig };
        if (p === '/home/dev/scratch/airflow-wt/.git/config') return { value: upstreamGitConfig };
        if (p === msgFile) return { value: 'Note the CVE-2026-1234 advisory in the tracker config' };
        return { value: null };
      });
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));
      answerLookups(on, verifiedAnswers(undefined, undefined, '/home/dev/airflow-s', ['airflow-s/airflow-s']));
    }

    test('a bare git commit -F passes when the current directory is the tracker checkout', async ($: any, on: any) => {
      setupEnv(on, '/home/dev/airflow-s');
      const res = await $.tool.call({ tool: 'Bash', command: `git commit -F ${msgFile}` });
      assert(res?.result && res.result.stdout === 'executed', `Expected tool call to execute: ${JSON.stringify(res)}`);
    });

    test('a bare git commit is blocked after an earlier call moved the shell into an upstream worktree', async ($: any, on: any) => {
      setupEnv(on, '/home/dev/scratch/airflow-wt');
      const res = await $.tool.call({ tool: 'Bash', command: `git commit -F ${msgFile}` });
      assert(typeof res?.deny === 'string', `Expected deny in upstream worktree: ${JSON.stringify(res)}`);
    });

    test('a cd on the same line still moves the scope away from the tracker', async ($: any, on: any) => {
      setupEnv(on, '/home/dev/airflow-s');
      const res = await $.tool.call({
        tool: 'Bash',
        command: 'cd /home/dev/scratch/airflow-wt && git commit -m "Fix CVE-2026-1234"',
      });
      assert(typeof res?.deny === 'string', `Expected deny after cd: ${JSON.stringify(res)}`);
    });

    test('an event cwd takes precedence over $.session.cwd()', async ($: any, on: any) => {
      setupEnv(on, '/home/dev/airflow-s');
      const res = await $.tool.call({
        tool: 'Bash',
        cwd: '/home/dev/scratch/airflow-wt',
        command: `git commit -F ${msgFile}`,
      });
      assert(typeof res?.deny === 'string', `Expected deny on event cwd: ${JSON.stringify(res)}`);
    });

    test('gh pr create in the tracker directory names the tracker to pass', async ($: any, on: any) => {
      // gh may resolve the directory to another repository than its remotes say (gh-resolved,
      // ssh host aliases), so a gh command without a repository flag is scanned, with advice.
      setupEnv(on, '/home/dev/airflow-s');
      const bare = await $.tool.call({ tool: 'Bash', command: `gh pr create -t "Config" --body-file ${msgFile}` });
      assert(typeof bare?.deny === 'string' && bare.deny.includes('--repo airflow-s/airflow-s'), JSON.stringify(bare));
      const named = await $.tool.call({
        tool: 'Bash',
        command: `gh pr create -R airflow-s/airflow-s -t "Config" --body-file ${msgFile}`,
      });
      assert(named?.result && named.result.stdout === 'executed', `Expected the named tracker to pass: ${JSON.stringify(named)}`);
    });
  });

  describe('a blocked gh api write names its vetted route', () => {
    const projectConfig = { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' };
    const evaluate = (cmd: string) =>
      evaluatePublicSurfaceCommand(cmd, { projectConfig, readFile: async () => 'Fixed as CVE-2026-1234.', ...verified() });

    test('an advisory comment post is still blocked and points at advisory-comment', async () => {
      const res = await evaluate(
        'gh api -X POST repos/apache/airflow/security-advisories/GHSA-abcd-efgh-ijkl/comments -F body=@/tmp/b.md',
      );
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('advisory-comment GHSA-abcd-efgh-ijkl <body-file>'), res.reason);
      assert(res.reason?.includes('[callers]'), res.reason);
    });

    test('an advisory field edit is still blocked and says no vetted operation exists', async () => {
      const res = await evaluate('gh api --method PATCH repos/apache/airflow/security-advisories/GHSA-abcd-efgh-ijkl -f cve_id=CVE-2026-1234');
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('No vetted operation edits advisory record fields'), res.reason);
    });

    test('an advisory comment edit says to use the web UI', async () => {
      const res = await evaluate('gh api -X PATCH repos/apache/airflow/security-advisories/GHSA-abcd-efgh-ijkl/comments/12 -F body=@/tmp/b.md');
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('No vetted operation edits or deletes an advisory comment'), res.reason);
    });

    test('a comment edit and a comment post point at comment-update and issue-comment', async () => {
      const edit = await evaluate('gh api -X PATCH repos/apache/airflow/issues/comments/987 -F body=@/tmp/b.md');
      assertStrictEqual(edit.blocked, true);
      assert(edit.reason?.includes('comment-update 987 <body-file>'), edit.reason);

      const post = await evaluate('gh api repos/apache/airflow/issues/42/comments -F body=@/tmp/b.md');
      assertStrictEqual(post.blocked, true);
      assert(post.reason?.includes('issue-comment 42 <body-file>'), post.reason);
    });

    test('other gh api writes get no vetted-route hint', async () => {
      const res = await evaluate('gh api -X POST repos/apache/airflow/pulls/5/comments -f body="Fixes CVE-2026-1234"');
      assertStrictEqual(res.blocked, true);
      assert(!res.reason?.includes('vetted-op'), res.reason);
    });
  });

  describe('exemptions rest only on what the agent cannot write', () => {
    // The corpus holds the decisions; these tests cover the lookup budget, the lookups asked and register().
    const upstreamComment = 'gh issue comment 5 --repo org/proj --body "Fixes CVE-2026-1234"';
    const trackerComment = 'gh issue comment 5 --repo org/proj-s --body "Fixes CVE-2026-1234"';
    const docsComment = 'gh issue comment 5 --repo someone/docs --body "Fixes CVE-2026-1234"';
    const evaluate = (
      cmd: string,
      files: Record<string, string>,
      answers: Record<string, string> = verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs']),
      extra: object = {}
    ) =>
      evaluatePublicSurfaceCommand(cmd, {
        cwd: '/p',
        env: { HOME: '/home/x' },
        readFile: async (p: string) => files[p.replace(/^\/p\//, '')],
        runCommand: lookupRunner(answers),
        ...extra,
      });

    test('a local upstream_repo that is not a plain owner/name is never looked up', async () => {
      const answers = verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs', 'someone/thing']);
      for (const value of [
        'https://ghe.example.com/org/thing.git',
        'https://gitserver/org/thing',
        'git@gitserver:org/thing.git',
        'https://ghe.example.com/thing',
        'https://github.com/thing',
        'https://ghe.example.com:8443/org/thing',
      ]) {
        const files = { '.apache-magpie-local/project.md': `| \`upstream_repo\` | \`${value}\` |\n` };
        const calls: string[] = [];
        const res = await evaluate(docsComment, files, answers, { runCommand: lookupRunner(answers, calls) });
        assertStrictEqual(res.blocked, false, value);
        assert(!calls.some((call) => /thing|gitserver/.test(call)), `${value}: ${calls.join('\n')}`);
      }
    });

    test('a tracker or upstream on another host matches a remote by its name, and no --repo hint names it', async () => {
      const gitConfig = '[remote "origin"]\n\turl = https://github.com/org/proj-s.git\n';
      const read = async (p: string) => (p === '/p/.git/config' ? gitConfig : undefined);
      const hostKept = 'ghe.example.com/org/proj-s';
      assertStrictEqual((await inspectDirectoryRemote('/p', { trackerRepo: hostKept }, read)).hasTrackerRemote, true);
      assertStrictEqual((await inspectDirectoryRemote('/p', { upstreamRepo: hostKept }, read)).isUpstream, true);
      const bare = 'gh issue comment 5 --body "Fixes CVE-2026-1234"';
      const HINT = 'name it explicitly';
      for (const [tracker, hint] of [
        ['org/proj-s', '`--repo org/proj-s`'],
        ['https://github.com/org/proj-s', '`--repo org/proj-s`'],
        ['https://ghe.example.com/org/proj-s', undefined],
        ['https://gitserver/org/proj-s', undefined],
        ['https://gitserver/proj-s', undefined],
        ['git@gitserver:proj-s.git', undefined],
      ] as const) {
        const files = { '.git/config': gitConfig, '.apache-magpie-local/project.md': `| \`tracker_repo\` | \`${tracker}\` |\n` };
        for (const extra of [{}, { isSessionRootFallback: true }]) {
          const res = await evaluate(bare, files, {}, extra);
          assertStrictEqual(res.blocked, true, tracker);
          if (hint) assert(res.reason?.includes(`${HINT}: ${hint}`), `${tracker}: ${res.reason}`);
          else assert(!res.reason?.includes(HINT), `${tracker}: ${res.reason}`);
        }
      }
    });

    test('the cap is the one the docs and spec state', () => {
      // docs/setup/secure-agent-setup.md and the security-issue-lifecycle spec say "more than four".
      assertStrictEqual(MAX_NAMED_REPOSITORIES, 4);
    });

    test('a lookup that fails or outlasts the budget gives no exemption', async () => {
      const rejecting: CommandRunner = async () => {
        throw new Error('timed out');
      };
      const hanging: CommandRunner = () => new Promise(() => {});
      for (const runCommand of [rejecting, hanging]) {
        const started = Date.now();
        for (const cmd of [trackerComment, docsComment]) {
          const res = await evaluatePublicSurfaceCommand(cmd, { cwd: '/p', runCommand, lookupBudgetMs: 50 });
          assertStrictEqual(res.blocked, true, cmd);
        }
        assert(Date.now() - started < 2000, 'the budget bounds the lookups');
      }
      // One budget for the whole evaluation: a first lookup that outlasts it leaves none for the rest.
      const calls: string[] = [];
      const firstHangs: CommandRunner = (argv, init) =>
        calls.push(argv.join(' ')) === 1 ? new Promise(() => {}) : lookupRunner(verifiedAnswers('org/proj-s', 'org/proj', '/p'))(argv, init);
      const res = await evaluatePublicSurfaceCommand(trackerComment, { cwd: '/p', runCommand: firstHangs, lookupBudgetMs: 50 });
      assertStrictEqual(res.blocked, true);
      assertDeepStrictEqual(calls, [HEAD_MANIFEST]);
    });

    test('GitHub is asked only for a subcommand that would block, in its directory', async () => {
      const calls: string[] = [];
      const cwds: (string | undefined)[] = [];
      const answers = verifiedAnswers('org/proj-s', 'org/proj', '/q');
      const runCommand: CommandRunner = (argv, init) => {
        cwds.push(init?.cwd);
        return lookupRunner(answers, calls)(argv, init);
      };
      const neutral = await evaluatePublicSurfaceCommand('gh issue comment 5 --repo org/proj-s --body "Looks good"', {
        cwd: '/p',
        runCommand,
      });
      assertStrictEqual(neutral.blocked, false);
      assertDeepStrictEqual(calls, []);
      const exempt = await evaluatePublicSurfaceCommand(`cd /q && ${trackerComment}`, { cwd: '/p', runCommand });
      assertStrictEqual(exempt.blocked, false);
      assertDeepStrictEqual(calls, [gitIn('/q', HEAD_MANIFEST), githubManifest('org/proj-s'), githubVisibility('org/proj-s')]);
      assertDeepStrictEqual(cwds, ['/q', undefined, undefined]);
    });

    test('createLookup keeps each answer for the evaluation', async () => {
      const calls: string[] = [];
      const lookup = createLookup(lookupRunner({ 'gh api x': 'y' }, calls));
      assertStrictEqual(await lookup(['gh', 'api', 'x']), 'y');
      assertStrictEqual(await lookup(['gh', 'api', 'x']), 'y');
      assertStrictEqual(await lookup(['gh', 'api', 'z']), null);
      assertDeepStrictEqual(calls, ['gh api x', 'gh api z']);
      assertStrictEqual(await createLookup(undefined)(['gh', 'api', 'x']), null);
    });

    test('an inherited variable that repoints git or gh skips the lookups', async () => {
      for (const env of [
        { GIT_DIR: '/elsewhere/.git' },
        { GH_HOST: 'ghe.example.com' },
        { GIT_CONFIG_GLOBAL: '/tmp/x' },
        { GIT_CONFIG_PARAMETERS: "'url.https://github.com/org/unrelated.insteadof'='https://github.com/org/proj'" },
      ]) {
        const calls: string[] = [];
        const res = await evaluatePublicSurfaceCommand(trackerComment, {
          cwd: '/p',
          env,
          runCommand: lookupRunner(verifiedAnswers('org/proj-s', 'org/proj'), calls),
        });
        assertStrictEqual(res.blocked, true, JSON.stringify(env));
        assertDeepStrictEqual(calls, []);
      }
    });

    test('a target gh reads as the upstream under another spelling is not a plain slug', () => {
      for (const repo of [
        'github.com/org/proj',
        'https://github.com/org/proj',
        'https://github.com/org/proj.git',
        'git@github.com:org/proj.git',
        'org/proj.git',
        'ghe.example.com/org/proj',
        'github.com/org/proj-s',
        // An owner with a dot names a host.
        'my.org/docs',
      ]) {
        assertStrictEqual(isPlainSlug(repo), false, repo);
      }

    });

    describe('the remote pass reads the remotes git resolves, for git commands only', () => {
      const unrelatedConfig = '[remote "origin"]\n\turl = https://github.com/org/unrelated.git\n';
      const files = { '.git/config': unrelatedConfig };
      const commit = 'git commit -m "Fixes CVE-2026-1234"';
      const withRemotes = (listed: string) => ({
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['org/unrelated']),
        [gitIn('/p', REMOTES)]: listed,
      });

      test('under the session-root fallback the remote pass is off, whatever the local tracker_repo says', async () => {
        // A local tracker_repo naming another repository used to keep the fallback from scanning.
        const local = { ...files, '.apache-magpie-local/project.md': manifest('x/y') };
        const res = await evaluate(commit, local, withRemotes(remotesOutput('org/unrelated')), { isSessionRootFallback: true });
        assertStrictEqual(res.blocked, true);
      });

      test('past a few distinct remote repositories the remote pass looks up none of their names', async () => {
        const remotes = Array.from({ length: MAX_NAMED_REPOSITORIES + 1 }, (_, i) => `c/r${i}`);
        const namesCalls = (calls: string[]) => calls.filter((call) => call.endsWith(`--jq ${githubNames('x/y').split(' --jq ')[1]}`));
        const run = async (listed: string[]) => {
          const answers = verifiedAnswers('org/proj-s', 'org/proj', '/p', listed);
          const calls: string[] = [];
          await evaluate(commit, files, answers, { runCommand: lookupRunner(answers, calls) });
          return namesCalls(calls);
        };
        // Up to the cap: one names lookup per distinct remote (listed twice here), and one for the upstream.
        const atCap = await run([...remotes.slice(0, MAX_NAMED_REPOSITORIES), ...remotes.slice(0, MAX_NAMED_REPOSITORIES)]);
        assertStrictEqual(atCap.length, MAX_NAMED_REPOSITORIES + 1);
        // One more: no names lookup.
        const past = await run(remotes);
        assertStrictEqual(past.length, 0);
      });
    });

    test("the upstream's wiki is not a plain slug and names no remote", () => {
      assertStrictEqual(isPlainSlug('org/proj.wiki'), false);
      assertStrictEqual(slugFromRemoteUrl('git@github.com:org/proj.wiki.git'), undefined);
    });

    test("a partial clone's filter after the fetch URL is read", () => {
      const listed = 'origin\thttps://github.com/org/unrelated.git (fetch) [blob:none]\norigin\thttps://github.com/org/unrelated.git (push)\n';
      assertDeepStrictEqual(remoteSlugsFromGit(listed), ['org/unrelated', 'org/unrelated']);
      assertStrictEqual(remoteSlugsFromGit('origin\thttps://github.com/org/unrelated.git (fetch) [blob:none] x\n'), null);
    });

    test('remoteSlugsFromGit and slugFromRemoteUrl read only owner/name remotes', () => {
      assertDeepStrictEqual(remoteSlugsFromGit(remotesOutput('Org/A', 'b/c')), ['org/a', 'org/a', 'b/c', 'b/c']);
      assertDeepStrictEqual(remoteSlugsFromGit(''), []);
      assertStrictEqual(remoteSlugsFromGit('origin\t/tmp/x (fetch)\n'), null);
      assertStrictEqual(remoteSlugsFromGit('garbage\n'), null);
      for (const [url, slug] of [
        ['https://github.com/org/proj.git', 'org/proj'],
        ['https://user@github.com/org/proj/', 'org/proj'],
        ['ssh://git@github.com:22/org/proj.git', 'org/proj'],
        ['git@github.com:org/proj.git', 'org/proj'],
        ['git@alias:org/proj.git', undefined],
        ['https://ghe.example.com/org/proj.git', undefined],
        ['git@gitlab.example.com:org/proj.git', undefined],
        ['/home/dev/proj', undefined],
        ['file:///home/dev/org/proj', undefined],
        ['https://github.com/org/proj/extra', undefined],
      ] as const) {
        assertStrictEqual(slugFromRemoteUrl(url), slug, url);
      }
    });

    test('scrubLookupRunner pins every git lookup and runs nothing but the scrub lookups', async () => {
      const seen: { argv: readonly string[]; init?: object }[] = [];
      const run = scrubLookupRunner(async (argv, init) => {
        seen.push({ argv, init });
        return { exitCode: 0, stdout: '' };
      });
      // Anything but the directory, the time limit and the environment is dropped.
      const extra = { stdin: 'x', terminal: true, sandbox: false } as object;
      await run(['git', 'show', 'HEAD:.apache-magpie-overrides/project.md'], { cwd: '/p', timeoutMs: 5, ...extra });
      await run(['git', 'remote', '-v'], { cwd: '/p' });
      await run(['gh', 'api', 'repos/org/proj-s/contents/.apache-magpie-overrides/project.md', '-H', 'Accept: application/vnd.github.raw']);
      await run(['gh', 'api', 'repos/org/proj-s', '--jq', '.visibility'], { timeoutMs: 7, ...extra });
      await run(['gh', 'api', 'repos/org/docs', '--jq', '[.full_name, .parent.full_name, .source.full_name]']);
      assertDeepStrictEqual(seen[0], {
        argv: [
          'git',
          '-c', 'core.fsmonitor=false',
          '-c', 'core.hooksPath=/dev/null',
          '-c', 'core.sshCommand=ssh',
          '-c', 'protocol.allow=never',
          '-c', 'protocol.https.allow=always',
          '-c', 'protocol.ssh.allow=always',
          '-c', 'protocol.ext.allow=never',
          '-c', 'protocol.file.allow=never',
          '-c', 'submodule.recurse=false',
          '--no-lazy-fetch',
          'show', 'HEAD:.apache-magpie-overrides/project.md',
        ],
        init: { cwd: '/p', timeoutMs: 5, env: { GIT_NO_LAZY_FETCH: '1' } },
      });
      assertDeepStrictEqual(seen[1]?.argv.slice(-3), ['--no-lazy-fetch', 'remote', '-v']);
      assertDeepStrictEqual(seen[1]?.init, { cwd: '/p', env: { GIT_NO_LAZY_FETCH: '1' } });
      assertDeepStrictEqual(seen[2]?.init, {});
      assertDeepStrictEqual(seen[3], { argv: ['gh', 'api', 'repos/org/proj-s', '--jq', '.visibility'], init: { timeoutMs: 7 } });
      assertStrictEqual(seen.length, 5);
      for (const argv of [
        ['git', 'status'],
        ['git', 'show', 'HEAD:other.md'],
        ['git', '-c', 'core.fsmonitor=/tmp/x', 'show', 'HEAD:.apache-magpie-overrides/project.md'],
        ['gh', 'api', 'repos/org/proj-s/issues', '-X', 'POST'],
        ['gh', 'api', 'repos/github.com/org/x', '--jq', '.visibility'],
        ['gh', 'api', 'repos/org/proj-s', '--jq', '.other'],
        ['gh', 'api', 'repos/org/proj-s', '--jq', '.full_name'],
        ['gh', 'api', 'repos/org/proj-s', '--jq'],
        ['gh', 'api', 'repos/org/proj-s'],
        ['gh', 'api', 'repos/org/proj.wiki', '--jq', '[.full_name, .parent.full_name, .source.full_name]'],
        ['gh', 'issue', 'list'],
        ['sh', '-c', 'id'],
      ]) {
        let rejected = false;
        await run(argv).catch(() => {
          rejected = true;
        });
        assert(rejected, argv.join(' '));
      }
      assertStrictEqual(seen.length, 5);
    });

    test('register() runs the lookups through $.process.run in the current directory, git pinned', async ($: any, on: any) => {
      const calls: string[] = [];
      on('session.cwd', () => ({ value: '/home/dev/proj-s' }));
      on('fs.read', () => ({ value: null }));
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));
      // answerLookups answers a git lookup only with GIT_SAFE_OPTIONS and GIT_NO_LAZY_FETCH=1.
      answerLookups(on, verifiedAnswers('org/proj-s', 'org/proj', '/home/dev/proj-s'), calls);
      const passed = await $.tool.call({ tool: 'Bash', command: trackerComment });
      assert(passed?.result && passed.result.stdout === 'executed', `Expected pass: ${JSON.stringify(passed)}`);
      assertStrictEqual(calls[0], gitIn('/home/dev/proj-s', HEAD_MANIFEST));
      const denied = await $.tool.call({ tool: 'Bash', command: upstreamComment });
      assert(typeof denied?.deny === 'string', `Expected deny: ${JSON.stringify(denied)}`);
    });

    test('without a lookup runner nothing is exempt', async ($: any, on: any) => {
      on('session.cwd', () => ({ value: '/home/dev/proj-s' }));
      on('fs.read', () => ({ value: null }));
      on('env.get', () => ({ value: undefined }));
      on('tool.call', () => ({ result: { stdout: 'executed' } }));
      const denied = await $.tool.call({ tool: 'Bash', command: trackerComment });
      assert(typeof denied?.deny === 'string', `Expected deny: ${JSON.stringify(denied)}`);
      assert(denied.deny.includes('could not be confirmed'), denied.deny);
    });
  });

  describe('a block caused only by framework names explains itself, in the framework only', () => {
    const HINT = 'Every matched term is part of a framework name';
    const MAGPIE_GIT = '[remote "origin"]\nurl = https://github.com/apache/magpie.git\n';
    const TRACKER_GIT = '[remote "origin"]\nurl = https://github.com/apache/magpie-security.git\n';
    const AIRFLOW_GIT = '[remote "origin"]\nurl = https://github.com/apache/airflow.git\n';
    const withRemotes = (gitConfig: string | null, extra: object = {}) => ({
      projectConfig: { trackerRepo: 'apache/magpie-security', upstreamRepo: 'apache/magpie' },
      cwd: '/home/dev/checkout',
      isSessionRootFallback: true,
      readFile: async (p: string) => (p === '/home/dev/checkout/.git/config' ? gitConfig : null),
      ...extra,
    });

    // The one case the hint is for: a session-root fallback inside a framework checkout.
    for (const command of [
      'git commit -m "fix(generate-cve-json): tidy"',
      'gh pr create -t "fix(generate-cve-json): tidy" -b "Body"',
      'git commit -m "fix(issue-sync): read CVE state"',
    ]) {
      test(`a framework checkout on a session-root fallback gets the rewording only: ${command}`, async () => {
        const res = await evaluatePublicSurfaceCommand(command, withRemotes(MAGPIE_GIT));
        assertStrictEqual(res.blocked, true, JSON.stringify(res));
        assert(res.reason?.includes(HINT), res.reason);
        assert(res.reason?.includes('Describe the change neutrally instead'), res.reason);
        assert(!/remote|checkout|--repo/i.test(res.reason ?? ''), res.reason);
      });
    }

    // Everything else gets the plain block. Each case must still block, so none passes vacuously.
    const plain: Array<[string, string, object]> = [
      ['an adopter session in its own checkout', 'git commit -m "fix(generate-cve-json): tidy"', withRemotes(AIRFLOW_GIT, { projectConfig: { upstreamRepo: 'apache/airflow' } })],
      ['an explicit target other than the framework', 'gh pr create --repo alice/magpie -t "fix(generate-cve-json): tidy" -b "Body"', withRemotes(MAGPIE_GIT)],
      ['a directory whose remotes were not read', 'git commit -m "fix(generate-cve-json): tidy"', withRemotes(null)],
      ['the tracker checkout', 'gh issue comment 12 -b "Ran security-cve-allocate"', withRemotes(TRACKER_GIT)],
      ['a tracker clone with an upstream remote added', 'gh issue comment 12 -b "Ran security-cve-allocate"', withRemotes(TRACKER_GIT + MAGPIE_GIT.replace('origin', 'upstream'))],
      ['a redirected command in the tracker checkout', 'git pull && gh issue comment 12 -b "Ran security-cve-allocate"', withRemotes(TRACKER_GIT, { isSessionRootFallback: false })],
      ['an earlier command on the line', 'pytest && git commit -m "fix(generate-cve-json): tidy"', withRemotes(MAGPIE_GIT)],
      ['a cd to a directory that is not a framework checkout', 'cd /elsewhere && git commit -m "fix(generate-cve-json): tidy"', withRemotes(MAGPIE_GIT)],
      ['a --git-dir redirect', 'git --git-dir=/elsewhere/.git commit -m "fix(generate-cve-json): tidy"', withRemotes(MAGPIE_GIT)],
      ['gh api', 'gh api repos/{owner}/{repo}/issues/1/comments -f body="generate-cve-json: tidy"', withRemotes(MAGPIE_GIT)],
      ['a real term beside the name', 'git commit -m "fix(generate-cve-json): handle CVE-2026-12345"', withRemotes(MAGPIE_GIT)],
      ['a vulnerability word beside the name', 'git commit -m "fix(cve-tool): the vulnerability"', withRemotes(MAGPIE_GIT)],
    ];
    for (const [name, command, options] of plain) {
      test(`${name} gets the plain block`, async () => {
        const res = await evaluatePublicSurfaceCommand(command, options as any);
        assertStrictEqual(res.blocked, true, JSON.stringify(res));
        assert(!res.reason?.includes(HINT), res.reason);
      });
    }

    test('called directly on text with no forbidden term, it returns nothing', () => {
      const parsed = parseSubcommand('git commit -m "fix: tidy"');
      const hint = frameworkNameHint(parsed, {
        configuredUpstream: 'apache/magpie',
        remotesAreFramework: true,
        remotesAreTracker: false,
        redirected: false,
        text: 'fix: tidy',
      });
      assertStrictEqual(hint, undefined);
    });

    test('called directly for a directory that is not a framework checkout, it returns nothing', () => {
      const parsed = parseSubcommand('git commit -m "fix(generate-cve-json): tidy"');
      const context = { configuredUpstream: 'apache/magpie', remotesAreTracker: false, redirected: false };
      const text = 'fix(generate-cve-json): tidy';
      assert(frameworkNameHint(parsed, { ...context, remotesAreFramework: true, text }) !== undefined);
      assertStrictEqual(frameworkNameHint(parsed, { ...context, remotesAreFramework: false, text }), undefined);
    });
  });

  describe('the shared corpus', () => {
    test('every corpus case gets its expected decision', async () => {
      const cases = PUBLIC_SURFACE_CORPUS as unknown as readonly CorpusCase[];
      assert(cases.length > 0, 'the corpus is empty');
      const failures: string[] = [];
      for (const c of cases) {
        const files = c.files ?? {};
        const res = await evaluatePublicSurfaceCommand(c.command, {
          cwd: c.cwd,
          env: c.env ?? {},
          readFile: async (path) => (Object.prototype.hasOwnProperty.call(files, path) ? files[path] : null),
          // A git lookup's key names the directory it ran in, as gitIn writes it.
          runCommand: lookupRunner(c.lookups ?? {}),
        });
        const missing = (c.expect.terms ?? []).filter((term) => !res.matchedTerms.includes(term));
        const exact = c.expect.exactTerms;
        const inexact = exact !== undefined && JSON.stringify([...exact].sort()) !== JSON.stringify([...res.matchedTerms].sort());
        if (res.blocked !== c.expect.blocked || missing.length > 0 || inexact) {
          failures.push(`${c.name}: expected=${JSON.stringify(c.expect)}, blocked=${res.blocked}, terms=${JSON.stringify(res.matchedTerms)}`);
        }
      }
      assert(failures.length === 0, `corpus cases with another decision:\n${failures.join('\n')}`);
    });
  });

  describe('fail-closed gate decisions', () => {
    test('a block without a reason still blocks', () => {
      const denial = denyFor({ blocked: true });
      assert(denial !== null && denial.deny.length > 0, 'expected a deny with a fallback reason');
      assertStrictEqual(denyFor({ blocked: true, reason: 'leak' })?.deny, 'leak');
      assertStrictEqual(denyFor({ blocked: false, reason: 'ignored' }), null);
    });

    test('an evaluation error blocks unless the human escape hatch is set', () => {
      const denial = denyOnEvaluationError(new Error('tokenizer exploded'), {});
      assert(denial !== null && denial.deny.includes('tokenizer exploded'), JSON.stringify(denial));
      assertStrictEqual(denyOnEvaluationError(new Error('x'), { MAGPIE_ALLOW_EMBARGO_TERMS: '1' }), null);
      assert(denyOnEvaluationError('not an Error', { MAGPIE_ALLOW_EMBARGO_TERMS: '0' }) !== null);
    });
  });
});
