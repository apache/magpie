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
    const defaultProject = {
      trackerRepo: 'airflow-s/airflow-s',
      upstreamRepo: 'apache/airflow',
    };

    test('a framework PR may name the framework identifiers', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create --repo apache/magpie --title "fix(security-cve-allocate): grant rollup-amend-latest" --body "Touches generate-cve-json"',
        { projectConfig: { upstreamRepo: 'apache/magpie' } }
      );
      assertStrictEqual(res.blocked, false);
    });

    test('a framework PR may use the bare record word', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create --repo apache/magpie --title "fix(issue-sync): read CVE state" --body "CVEs with no record are skipped"',
        { projectConfig: { upstreamRepo: 'apache/magpie' } }
      );
      assertStrictEqual(res.blocked, false);
    });

    test('a framework PR whose target an environment variable could steer still blocks the bare record word', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create --repo apache/magpie --title "fix(issue-sync): read CVE state" --body "CVEs with no record are skipped"',
        { projectConfig: { upstreamRepo: 'apache/magpie' }, env: { GH_HOST: 'example.com' } }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE'));
    });

    test('a framework PR after a segment that may change the environment still blocks the bare record word', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'export GH_HOST=example.com; gh pr create --repo apache/magpie --title "fix(issue-sync): read CVE state" --body "x"',
        { projectConfig: { upstreamRepo: 'apache/magpie' } }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE'));
    });

    test('an adopter PR still blocks the bare record word', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create -R apache/airflow --title "Read CVE state" --body "CVEs with no record are skipped"',
        { projectConfig: defaultProject }
      );
      assertStrictEqual(res.blocked, true);
      assertDeepStrictEqual(res.matchedTerms, ['CVE']);
    });

    test('a framework PR still blocks ids', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create --repo apache/magpie --title "cve-allocate: handle CVE-2026-12345"',
        { projectConfig: { upstreamRepo: 'apache/magpie' } }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('an adopter PR naming a framework skill still blocks', async () => {
      // In an adopter's public PR the skill name itself reveals the security context.
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create -R apache/airflow --title "Follow-up from security-cve-allocate run"',
        { projectConfig: defaultProject }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE'));
    });

    test('a framework PR may name security-family skills, tools and files', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create --repo apache/magpie --title "fix(dependency-vulnerability-audit): read the lock" ' +
          '--body "Touches plugins/magpie-security/skills/issue-sync/github-advisory.md, tools/cve-tool-vulnogram and advisory-view"',
        { projectConfig: { upstreamRepo: 'apache/magpie' } }
      );
      assertStrictEqual(res.blocked, false);
    });

    test('a framework PR still blocks a CVE id glued to a framework name', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create --repo apache/magpie --title "generate-cve-json CVE-2026-12345"',
        { projectConfig: { upstreamRepo: 'apache/magpie' } }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('a framework PR still blocks security-fix framing and prose terms', async () => {
      for (const title of [
        'cve-tool: security fix for the parser',
        'github-advisory.md: describe the vulnerability',
        'dependency-vulnerability-audit: path traversal in the reader',
        'generate-cve-json: CVE advisory wording',
        'CVE wording: exploit the parser',
      ]) {
        const res = await evaluatePublicSurfaceCommand(`gh pr create --repo apache/magpie --title "${title}"`, {
          projectConfig: { upstreamRepo: 'apache/magpie' },
        });
        assertStrictEqual(res.blocked, true, title);
      }
    });

    test('an adopter PR naming the security-family files still blocks', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh pr create -R apache/airflow --title "Follow the github-advisory.md flow and dependency-vulnerability-audit"',
        { projectConfig: defaultProject }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('advisory'));
      assert(res.matchedTerms.includes('vulnerability'));
    });

    test('naming the framework in the text does not make the target the framework', async () => {
      // An adopter upstream checkout: the message claims the framework, the remote does not.
      const configs: Record<string, string> = {
        '/home/user/airflow/.git/config': '[remote "origin"]\nurl = https://github.com/apache/airflow.git\n',
      };
      const res = await evaluatePublicSurfaceCommand(
        'git commit -m "repo: apache/magpie --repo apache/magpie fix(security-cve-allocate)"',
        { projectConfig: defaultProject, cwd: '/home/user/airflow', readFile: async (p: string) => configs[p] }
      );
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE'));
    });

    test('a magpie-like repo name does not count as the framework', async () => {
      const res = await evaluatePublicSurfaceCommand(
        'gh issue create --repo someone/magpie --title "cve-allocate is slow"',
        { projectConfig: { upstreamRepo: 'apache/magpie' } }
      );
      assertStrictEqual(res.blocked, true);
    });

    describe('framework identifiers rely only on a trustworthy repository context', () => {
      const magpieProject = { upstreamRepo: 'apache/magpie' };
      const configs: Record<string, string> = {
        '/home/user/magpie/.git/config': '[remote "origin"]\nurl = https://github.com/apache/magpie.git\n',
      };
      const inMagpie = { projectConfig: magpieProject, cwd: '/home/user/magpie', readFile: async (p: string) => configs[p] };

      test('a plain commit in a framework checkout may name the identifiers', async () => {
        const res = await evaluatePublicSurfaceCommand('git commit -m "fix(cve-allocate): grant amend"', inMagpie);
        assertStrictEqual(res.blocked, false);
      });

      test('a plain commit in a framework checkout still blocks a CVE id', async () => {
        const res = await evaluatePublicSurfaceCommand('git commit -m "fix(cve-tool): handle CVE-2026-12345"', inMagpie);
        assertStrictEqual(res.blocked, true);
        assert(res.matchedTerms.includes('CVE id'));
      });

      for (const command of [
        'GIT_DIR=/elsewhere/.git git commit -m "fix(cve-allocate): grant amend"',
        'git --git-dir=/elsewhere/.git commit -m "fix(cve-allocate): grant amend"',
        'git --work-tree=/elsewhere commit -m "fix(cve-allocate): grant amend"',
        'cd /elsewhere && git commit -m "fix(cve-allocate): grant amend"',
        'bash -c \'git commit -m "fix(cve-allocate): grant amend"\'',
      ]) {
        test(`a redirected command does not count as the framework: ${command}`, async () => {
          const res = await evaluatePublicSurfaceCommand(command, inMagpie);
          assertStrictEqual(res.blocked, true);
        });
      }

      test('a session-root fallback does not count as the framework', async () => {
        const res = await evaluatePublicSurfaceCommand('git commit -m "fix(cve-allocate): grant amend"', {
          ...inMagpie,
          isSessionRootFallback: true,
        });
        assertStrictEqual(res.blocked, true);
      });
    });

    test('allows clean neutral commit', async () => {
      const res = await evaluatePublicSurfaceCommand('git commit -m "Fix asset graph view"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, false);
      assertDeepStrictEqual(res.matchedTerms, []);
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

    test('blocks git commit with attached -m"..." (no whitespace)', async () => {
      const res = await evaluatePublicSurfaceCommand('git commit -m"Fix CVE-2026-5555"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('blocks git commit with attached -am"..." flag', async () => {
      const res = await evaluatePublicSurfaceCommand('git commit -am"Prevent critical SSRF bug"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('SSRF'));
    });

    test('blocks git tag with forbidden terms in annotated message', async () => {
      const res = await evaluatePublicSurfaceCommand('git tag -a v1.0.0 -m "Release with CVE-2026-1111 fix"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('blocks gh pr edit containing forbidden terms', async () => {
      const res = await evaluatePublicSurfaceCommand('gh pr edit 50 -R apache/airflow --title "Fix CVE-2026-9999"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('blocks gh pr review containing forbidden terms', async () => {
      const res = await evaluatePublicSurfaceCommand('gh pr review 50 -R apache/airflow --body "Looks good, fixes the SSRF"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('SSRF'));
    });

    test('blocks gh issue comment containing forbidden terms', async () => {
      const res = await evaluatePublicSurfaceCommand('gh issue comment 50 -R apache/airflow -b "Confirmed auth-bypass vulnerability"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('auth bypass'));
      assert(res.matchedTerms.includes('vulnerability'));
    });

    test('blocks gh api comment creation with forbidden terms', async () => {
      const res = await evaluatePublicSurfaceCommand('gh api repos/apache/airflow/issues/1/comments -f body="Fixed CVE-2026-1000"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('per-subcommand isolation: blocks leaking subcommand even if previous targets tracker', async () => {
      const multiCmd = 'gh pr view 1 -R airflow-s/airflow-s; gh pr comment 2 -R apache/airflow -b "Fixes CVE-2026-9999 SSRF"';
      const res = await evaluatePublicSurfaceCommand(multiCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
      assert(res.matchedTerms.includes('SSRF'));
    });

    test('newline separation: detects command separated by newline', async () => {
      const newlineCmd = 'git status\ngit commit -m "Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(newlineCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('multi-command sequence: git commit clean && gh pr create leaking', async () => {
      const seqCmd = 'git commit -m "Neutral message" && gh pr create -R apache/airflow -t "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(seqCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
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

    test('resolves file path relative to git -C directory', async () => {
      const mockFiles: Record<string, string> = {
        '/upstream/msg.txt': 'Neutral headline\n\nFixes critical SSRF vulnerability.',
      };
      const res = await evaluatePublicSurfaceCommand('git -C /upstream commit -F msg.txt', {
        projectConfig: defaultProject,
        readFile: async (p) => mockFiles[p],
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('SSRF'));
      assert(res.matchedTerms.includes('vulnerability'));
    });

    test('blocks dynamic input pipelines when forbidden terms appear in command line', async () => {
      const pipeCmd = 'echo "Fixes critical SSRF vulnerability" | gh pr create -R apache/airflow -t "Fix" --body-file -';
      const res = await evaluatePublicSurfaceCommand(pipeCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('SSRF'));
    });

    test('fails closed on indeterminate dynamic inputs (variables, command substitution, stdin, --fill)', async () => {
      // Variable in commit message
      const varCmd = await evaluatePublicSurfaceCommand('git commit -m "$COMMIT_MSG"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(varCmd.blocked, true);
      assert(varCmd.matchedTerms.includes('dynamic input'));
      assert(varCmd.reason?.includes('indeterminate dynamic input'));

      // Command substitution
      const subCmd = await evaluatePublicSurfaceCommand('git commit -m "$(cat /tmp/msg.txt)"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(subCmd.blocked, true);
      assert(subCmd.matchedTerms.includes('dynamic input'));

      // Piped stdin
      const stdinCmd = await evaluatePublicSurfaceCommand('cat msg.txt | git commit -F -', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(stdinCmd.blocked, true);
      assert(stdinCmd.matchedTerms.includes('dynamic input'));

      // gh pr create --fill
      const fillCmd = await evaluatePublicSurfaceCommand('gh pr create -R apache/airflow --fill', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(fillCmd.blocked, true);
      assert(fillCmd.matchedTerms.includes('dynamic input'));

      // Process substitution <(...)
      const procSubCmd = await evaluatePublicSurfaceCommand('git commit -F <(echo test)', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(procSubCmd.blocked, true);
      assert(procSubCmd.matchedTerms.includes('dynamic input'));
    });

    test('handles git commit --amend: blocks indeterminate reuse; allows clean explicit message', async () => {
      // Amend without message flag reuses unverified prior commit -> blocked
      const bareAmend = await evaluatePublicSurfaceCommand('git commit --amend', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(bareAmend.blocked, true);
      assert(bareAmend.matchedTerms.includes('dynamic input'));

      const noEditAmend = await evaluatePublicSurfaceCommand('git commit --amend --no-edit', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(noEditAmend.blocked, true);
      assert(noEditAmend.matchedTerms.includes('dynamic input'));

      // Amend with explicit clean message -> allowed
      const cleanAmend = await evaluatePublicSurfaceCommand('git commit --amend -m "Update asset graph view"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(cleanAmend.blocked, false);

      // Amend with explicit leaking message -> blocked on terms
      const leakingAmend = await evaluatePublicSurfaceCommand('git commit --amend -m "Fix CVE-2026-9999 SSRF"', {
        projectConfig: defaultProject,
      });
      assertStrictEqual(leakingAmend.blocked, true);
      assert(leakingAmend.matchedTerms.includes('CVE id'));
      assert(leakingAmend.matchedTerms.includes('SSRF'));
    });

    test('allows commands explicitly targeting the private security tracker', async () => {
      const trackerCmd = 'gh pr comment 45 -R airflow-s/airflow-s -b "Confirmed SSRF fix for CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(trackerCmd, {
        projectConfig: defaultProject,
        ...verified(),
      });
      assertStrictEqual(res.blocked, false);
    });

    describe('repository targeting: only a simple gh command is exempt or skipped', () => {
      const project = { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' };
      const noUpstream = { trackerRepo: 'airflow-s/airflow-s' };
      const body = '-t "Fix CVE-2026-1234" -b "notes"';
      const run = (cmd: string, opts: Record<string, unknown> = {}) =>
        evaluatePublicSurfaceCommand(cmd, {
          projectConfig: project,
          ...verified(undefined, undefined, undefined, undefined, ['apache/airflow-site', 'someone/docs']),
          ...opts,
        });

      test('plain tracker and unrelated-repository commands still pass', async () => {
        for (const cmd of [
          'gh issue comment 5 -R airflow-s/airflow-s -b "CVE-2026-1234 SSRF"',
          `gh pr create -R airflow-s/airflow-s ${body}`,
          `gh pr create --repo=airflow-s/airflow-s -H fix -B main --label bug --draft ${body}`,
          `gh pr create --repo apache/airflow-site ${body}`,
          `gh issue create -R someone/docs ${body}`,
          `gh -R airflow-s/airflow-s pr create ${body}`,
          `gh pr -R airflow-s/airflow-s create ${body}`,
        ]) {
          const res = await run(cmd);
          assertStrictEqual(res.blocked, false, cmd);
          assertStrictEqual(parseSubcommand(cmd).ghSimple, true, cmd);
        }
      });

      test('a verb hidden behind another flag is still a public surface', async () => {
        const cmd = 'gh pr -R apache/airflow --body "CVE-2026-1234" comment 7';
        assertStrictEqual(parseSubcommand(cmd).isPublicSurfaceCommand, true);
        assertStrictEqual((await run(cmd)).blocked, true);
        assertStrictEqual((await run('gh issue --title x -R airflow-s/airflow-s create -b "CVE-2026-1234"')).blocked, true);
        assertStrictEqual((await run('gh --hostname x pr create -R airflow-s/airflow-s -b "CVE-2026-1234"')).blocked, true);
      });

      test('a target behind an ambiguous flag or a public PR URL is not trusted', async () => {
        assertStrictEqual(
          (await run('gh pr review -R airflow-s/airflow-s -a https://github.com/apache/airflow/pull/7 -b "CVE-2026-1234"')).blocked,
          true
        );
        assertStrictEqual(
          (await run('gh pr comment https://github.com/apache/airflow/pull/7 -R airflow-s/airflow-s -b "CVE-2026-1234"')).blocked,
          true
        );
        for (const flag of ['-r', '-a', '-c', '-s', '-m', '-p', '-f', '-l', '-d', '--some-new-flag']) {
          assertStrictEqual((await run(`gh pr create ${flag} -R airflow-s/airflow-s ${body}`)).blocked, true, flag);
          assertStrictEqual((await run(`gh issue create -R someone/docs ${flag} x ${body}`)).blocked, true, flag);
        }
      });

      test('a second repository flag, grouped short flags, `--` and shell quoting are not simple', async () => {
        for (const cmd of [
          'gh issue develop -R airflow-s/airflow-s -l -R apache/airflow -b "CVE-2026-1234"',
          `gh -R airflow-s/airflow-s pr create -R airflow-s/airflow-s ${body}`,
          `gh pr create -dR airflow-s/airflow-s ${body}`,
          `gh pr create -R airflow-s/airflow-s -- ${body}`,
          `gh pr create -R airflow-s/airflow-s -t $'Fix CVE-2026-1234' -b x`,
          `gh pr create -R airflow-s/airflow-s -t "Fix CVE-2026-1234 \`id\`" -b x`,
          `gh pr create -R airflow-s/airflow-s -t Fix-CVE-2026-1234-[x] -b x`,
          `gh pr create -R airflow-s/airflow-s -t "Fix CVE-2026-1234 $HOME" -b x`,
          `gh pr create -R airflow-s/airflow-s -t $"Fix CVE-2026-1234" -b x`,
        ]) {
          assertStrictEqual((await run(cmd, { projectConfig: noUpstream })).blocked, true, cmd);
        }
        assertStrictEqual(parseSubcommand('gh pr create --title x --body "-Rairflow-s/airflow-s"').targetRepo, undefined);
      });

      test('a brace-expanded repository is dynamic input, before any skip', async () => {
        assertStrictEqual(hasUnquotedBraceExpansion('gh pr create -R {airflow-s,apache}/airflow'), true);
        assertStrictEqual(hasUnquotedBraceExpansion('gh pr create -t "x {a,b}" -b \'{c,d}\''), false);
        assertStrictEqual((await run('gh pr create --repo=apache/{magpie,airflow} -t "CVE-2026-1234" -b x')).blocked, true);
        assertStrictEqual((await run('gh pr create --repo=someone/{docs,site} -t "Fix CVE-2026-1234" -b x')).blocked, true);
      });

      test('gh context variables, set or inherited, and earlier env-changing segments remove trust', async () => {
        for (const env of ['GH_HOST=x', 'GH_CONFIG_DIR=/tmp/x', 'GH_ENTERPRISE_TOKEN=x', 'GITHUB_ENTERPRISE_TOKEN=x', 'HOME=/tmp/x', 'XDG_CONFIG_HOME=/tmp/x', 'env GH_HOST=x']) {
          assertStrictEqual((await run(`${env} gh pr create -R airflow-s/airflow-s ${body}`)).blocked, true, env);
          assertStrictEqual((await run(`${env} gh pr create -R someone/docs ${body}`)).blocked, true, env);
        }
        for (const name of ['GH_HOST', 'GH_CONFIG_DIR', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN', 'XDG_CONFIG_HOME']) {
          const res = await run(`gh pr create -R airflow-s/airflow-s ${body}`, { env: { [name]: 'x' } });
          assertStrictEqual(res.blocked, true, name);
        }
        // An inherited HOME is not a disqualifier (it is always set).
        assertStrictEqual((await run(`gh pr create -R airflow-s/airflow-s ${body}`, { env: { HOME: '/home/x' } })).blocked, false);
        for (const prefix of ['export GH_HOST=x; ', 'GH_CONFIG_DIR=/tmp/x; ', 'eval true; ', 'source ./env.sh; ', 'false && cd /x; ']) {
          assertStrictEqual((await run(`${prefix}gh pr create -R airflow-s/airflow-s ${body}`)).blocked, true, prefix);
          assertStrictEqual((await run(`${prefix}gh pr create -R someone/docs ${body}`)).blocked, true, prefix);
        }
      });

      test('quoted ? [x] {} keep a tracker command simple', async () => {
        for (const cmd of [
          'gh issue comment 5 -R airflow-s/airflow-s -b "CVE-2026-1234: see [x] done? {ok}"',
          "gh issue comment 5 -R airflow-s/airflow-s -b 'CVE-2026-1234: see [x] done? {a,b} $HOME'",
        ]) {
          assertStrictEqual(parseSubcommand(cmd).ghSimple, true, cmd);
          assertStrictEqual((await run(cmd)).blocked, false, cmd);
        }
        assertStrictEqual(shellActiveText(`a "b $c [d]" 'e $f' $'g' h`), 'a $  $ h');
      });

      test('a positional holding / together with a repository flag is not simple', async () => {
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
          assertStrictEqual((await run(cmd)).blocked, true, sel);
        }
      });

      test('release create scans the real tag after a repository flag', async () => {
        for (const cmd of [
          'gh release -R apache/airflow create v1-CVE-2026-1234 --notes normal',
          'gh release create -R apache/airflow v1-CVE-2026-1234 --notes normal',
          'gh release create --repo apache/airflow v1 dist/CVE-2026-1234.zip --notes normal',
        ]) {
          const res = await run(cmd);
          assertStrictEqual(res.blocked, true, cmd);
          assert(res.matchedTerms.includes('CVE id'), cmd);
        }
      });

      test('the scan-whole fallback reads files in every spelling', async () => {
        const files: Record<string, string> = { '/w/notes.md': 'Fix CVE-2026-1234', '/tmp/x': 'Fix CVE-2026-1234' };
        const readFile = async (p: string) => files[p];
        for (const cmd of [
          'gh gist create notes.md',
          'gh gist create -d desc notes.md',
          'gh release edit v1 -F/tmp/x',
          'gh release edit v1 -F=/tmp/x',
          'gh release edit v1 --notes-file=/tmp/x',
          'gh pr --body-file /tmp/x -R airflow-s/airflow-s comment 7',
        ]) {
          const res = await evaluatePublicSurfaceCommand(cmd, { projectConfig: noUpstream, cwd: '/w', readFile });
          assertStrictEqual(res.blocked, true, cmd);
        }
        // A named file that cannot be read fails closed; a word that is no file is just a word.
        const missing = await evaluatePublicSurfaceCommand('gh release edit v1 -F/tmp/missing', { projectConfig: noUpstream, cwd: '/w', readFile });
        assertStrictEqual(missing.blocked, true);
        const plain = await evaluatePublicSurfaceCommand('gh gist create notes-missing.md', { projectConfig: noUpstream, cwd: '/w', readFile });
        assertStrictEqual(plain.blocked, false);
        assertStrictEqual((await evaluatePublicSurfaceCommand('gh gist create -', { projectConfig: noUpstream })).blocked, true);
      });

      test('declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing', async () => {
        for (const prefix of [
          'declare -x GH_HOST=x; ',
          'typeset -x GH_HOST=x; ',
          'set -a; ',
          'read GH_HOST < f; ',
          'printf -v GH_HOST x; ',
          'alias gh=echo; ',
          'unset GH_CONFIG_DIR; ',
          'PATH=/tmp/bin; ',
          'gh() { :; }; ',
          'function gh { :; }; ',
        ]) {
          assertStrictEqual((await run(`${prefix}gh pr create -R airflow-s/airflow-s ${body}`)).blocked, true, prefix);
          assertStrictEqual((await run(`${prefix}gh pr create -R someone/docs ${body}`)).blocked, true, prefix);
        }
      });

      test('a selector positional is not simple even without a repository flag, also from the tracker checkout', async () => {
        const trackerCheckout: Record<string, string> = {
          '/work/tracker/.git/config': '[remote "origin"]\n\turl = https://github.com/airflow-s/airflow-s.git\n',
          '/work/docs/.git/config': '[remote "origin"]\n\turl = https://github.com/someone/docs.git\n',
        };
        const inDir = (cwd: string) => ({
          cwd,
          readFile: async (p: string) => trackerCheckout[p],
          // Only the tracker checkout has the manifest committed at HEAD.
          ...verified(undefined, undefined, cwd === '/work/tracker' ? cwd : '/nowhere', ['airflow-s/airflow-s']),
        });
        for (const sel of [
          'https://github.com/airflow-s/airflow-s/pull/7/',
          'https://ghe.example.com/apache/airflow/pull/7',
          'http://github.com/airflow-s/airflow-s/pull/7?x=1',
          'apache/airflow#7',
          'airflow-s/airflow-s#7',
        ]) {
          const cmd = `gh pr comment ${sel} -b "CVE-2026-1234"`;
          assertStrictEqual(parseSubcommand(cmd).ghSimple, false, sel);
          assertStrictEqual((await run(cmd, inDir('/work/tracker'))).blocked, true, sel);
          assertStrictEqual((await run(cmd, inDir('/work/docs'))).blocked, true, sel);
        }
        // An exact github.com URL names its target: the upstream's is blocked, the tracker's passes.
        const upstreamUrl = 'gh pr comment https://github.com/apache/airflow/pull/7 -b "CVE-2026-1234"';
        assertStrictEqual((await run(upstreamUrl, inDir('/work/tracker'))).blocked, true);
        const trackerUrl = 'gh pr comment https://github.com/airflow-s/airflow-s/pull/7 -b "CVE-2026-1234"';
        assertStrictEqual((await run(trackerUrl, inDir('/work/tracker'))).blocked, false);
        // From a checkout without the manifest at HEAD, nothing names the tracker: scanned.
        assertStrictEqual((await run(trackerUrl, inDir('/work/docs'))).blocked, true);
        // Two URLs are not simple.
        assertStrictEqual(parseSubcommand(`${trackerUrl} https://github.com/apache/airflow/pull/8`).ghSimple, false);
        // A gh command naming no repository is scanned in any checkout: gh may resolve the
        // directory to another repository than its remotes say (gh-resolved, ssh aliases).
        const inTracker = await run('gh pr comment 7 -b "CVE-2026-1234"', inDir('/work/tracker'));
        assertStrictEqual(inTracker.blocked, true);
        assert(inTracker.reason?.includes('--repo airflow-s/airflow-s'), inTracker.reason);
        assertStrictEqual((await run('gh pr comment 7 -b "CVE-2026-1234"', inDir('/work/docs'))).blocked, true);
        // ...but not when it is not simple.
        assertStrictEqual((await run('gh pr comment 7 -a x -b "CVE-2026-1234"', inDir('/work/tracker'))).blocked, true);
      });

      test('--hostname makes a command not simple', async () => {
        const cmd = `gh pr create -R airflow-s/airflow-s --hostname ghe.example.com ${body}`;
        assertStrictEqual(parseSubcommand(cmd).ghSimple, false);
        assertStrictEqual((await run(cmd)).blocked, true);
        assertStrictEqual((await run(`gh pr create -R someone/docs --hostname=ghe.example.com ${body}`)).blocked, true);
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

    test('allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo', async () => {
      // Adopter docs repo is not upstreamRepo -> passes unchecked
      const docsRepoCmd = 'gh pr comment 45 -R apache/airflow-site -b "Update CVE-2026-1234 advisory docs"';
      const docsRes = await evaluatePublicSurfaceCommand(docsRepoCmd, {
        projectConfig: defaultProject,
        ...verified(undefined, undefined, undefined, undefined, ['apache/airflow-site', 'apache/magpie']),
      });
      assertStrictEqual(docsRes.blocked, false, 'docsRes should not be blocked');

      // Framework repo is not upstreamRepo -> passes unchecked
      const frameworkCmd = 'gh pr comment 1 -R apache/magpie -b "fix(generate-cve-json): CVE parser"';
      const frameworkRes = await evaluatePublicSurfaceCommand(frameworkCmd, {
        projectConfig: defaultProject,
        ...verified(undefined, undefined, undefined, undefined, ['apache/airflow-site', 'apache/magpie']),
      });
      assertStrictEqual(frameworkRes.blocked, false, 'frameworkRes should not be blocked');

      // Upstream repo is strictly blocked
      const upstreamCmd = 'gh pr comment 45 -R apache/airflow -b "Fix CVE-2026-1234"';
      const upstreamRes = await evaluatePublicSurfaceCommand(upstreamCmd, {
        projectConfig: defaultProject,
        ...verified(undefined, undefined, undefined, undefined, ['apache/airflow-site', 'apache/magpie']),
      });
      assertStrictEqual(upstreamRes.blocked, true, 'upstreamRes should be blocked');
      assert(upstreamRes.matchedTerms.includes('CVE id'));

      // If upstream_repo happens to contain 'private' or end in '-s', it does NOT fail open on naming
      const upstreamWithPrivate = 'gh pr comment 45 -R myorg/foo-private -b "Fix SSRF"';
      const resPrivate = await evaluatePublicSurfaceCommand(upstreamWithPrivate, {
        projectConfig: { trackerRepo: 'other-s/other-s', upstreamRepo: 'myorg/foo-private' },
      });
      assertStrictEqual(resPrivate.blocked, true, 'resPrivate should be blocked');
      assert(resPrivate.matchedTerms.includes('SSRF'));

      // Custom tracker repo not ending in '-s' is properly exempt
      const customTrackerCmd = 'gh pr comment 1 -R apache/foo-security -b "Investigating CVE-2026-9999"';
      const customTrackerRes = await evaluatePublicSurfaceCommand(customTrackerCmd, {
        projectConfig: { trackerRepo: 'apache/foo-security', upstreamRepo: 'apache/foo' },
        ...verified('apache/foo-security', 'apache/foo'),
      });
      assertStrictEqual(customTrackerRes.blocked, false, 'customTrackerRes should not be blocked');

      // Clean commit in unconfigured repository passes
      const unconfiguredCleanRes = await evaluatePublicSurfaceCommand('git commit -m "refactor(json): handle schema validation"', {
        projectConfig: {},
      });
      assertStrictEqual(unconfiguredCleanRes.blocked, false, 'unconfiguredCleanRes should not be blocked');

      // Leaking commit in unconfigured repository fails closed
      const unconfiguredLeakingRes = await evaluatePublicSurfaceCommand('git commit -m "fix(generate-cve-json): validate CVE schema"', {
        projectConfig: {},
      });
      assertStrictEqual(unconfiguredLeakingRes.blocked, true, 'unconfiguredLeakingRes should be blocked');

      // Commands targeting non-upstream repos pass unchecked
      const magpiePrRes = await evaluatePublicSurfaceCommand('gh pr create -R apache/magpie -t "fix(generate-cve-json): fix vulnerability test"', {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        ...verified(undefined, undefined, undefined, undefined, ['apache/airflow-site', 'apache/magpie']),
      });
      assertStrictEqual(magpiePrRes.blocked, false, 'magpiePrRes should not be blocked');

      // git -C in unrelated repo (verified via remote inspection) passes; git -C in upstream repo blocks
      const mockGitConfigs: Record<string, string> = {
        '/home/user/magpie/.git/config': '[remote "origin"]\nurl = https://github.com/apache/magpie.git\n',
        '/home/user/airflow/.git/config': '[remote "origin"]\nurl = https://github.com/apache/airflow.git\n',
      };
      const unrelatedGitCwd = await evaluatePublicSurfaceCommand('git -C /home/user/magpie commit -m "fix: CVE test"', {
        projectConfig: defaultProject,
        ...verified(undefined, undefined, '/home/user/magpie', ['apache/magpie']),
        readFile: async (p) => mockGitConfigs[p],
      });
      assertStrictEqual(unrelatedGitCwd.blocked, false, 'unrelatedGitCwd should not be blocked');

      const upstreamGitCwd = await evaluatePublicSurfaceCommand('git -C /home/user/airflow commit -m "fix: CVE-2026-1234"', {
        projectConfig: defaultProject,
        ...verified(undefined, undefined, '/home/user/airflow', ['apache/airflow']),
        readFile: async (p) => mockGitConfigs[p],
      });
      assertStrictEqual(upstreamGitCwd.blocked, true, 'upstreamGitCwd should be blocked');

      // Fork of upstream repo (e.g. contributor/airflow) MUST be blocked — cannot fail open!
      const forkGitConfigs: Record<string, string> = {
        '/home/user/fork/.git/config': '[remote "origin"]\nurl = https://github.com/contributor/airflow.git\n',
      };
      const forkGitCwd = await evaluatePublicSurfaceCommand('git -C /home/user/fork commit -m "Fix CVE-2026-1234 in fork"', {
        projectConfig: defaultProject,
        ...verified(undefined, undefined, '/home/user/fork', ['contributor/airflow']),
        readFile: async (p) => forkGitConfigs[p],
      });
      assertStrictEqual(forkGitCwd.blocked, true, 'forkGitCwd should be blocked');
      assert(forkGitCwd.matchedTerms.includes('CVE id'));

      // PR creation targeting a fork of upstream MUST be blocked
      const forkPrRes = await evaluatePublicSurfaceCommand('gh pr create -R contributor/airflow -t "Fix CVE-2026-1234"', {
        projectConfig: defaultProject,
        ...verified(),
      });
      assertStrictEqual(forkPrRes.blocked, true, 'forkPrRes should be blocked');
      assert(forkPrRes.matchedTerms.includes('CVE id'));

      // Git worktree with .git file pointing to gitdir: ... must be inspected and blocked if upstream
      const worktreeConfigs: Record<string, string> = {
        '/home/user/worktree/.git': 'gitdir: /home/user/main-repo/.git/worktrees/fix-branch\n',
        '/home/user/main-repo/.git/worktrees/fix-branch/config': '[remote "origin"]\nurl = https://github.com/apache/airflow.git\n',
      };
      const worktreeRes = await evaluatePublicSurfaceCommand('git -C /home/user/worktree commit -m "Fix CVE-2026-1234"', {
        projectConfig: defaultProject,
        ...verified(undefined, undefined, '/home/user/worktree', ['apache/airflow']),
        readFile: async (p) => worktreeConfigs[p],
      });
      assertStrictEqual(worktreeRes.blocked, true, 'worktreeRes should be blocked');
      assert(worktreeRes.matchedTerms.includes('CVE id'));
    });

    test('tracks cd across sub-commands and blocks upstream leaks', async () => {
      const mockGitConfigs: Record<string, string> = {
        '/workspace/upstream/.git/config': '[remote "origin"]\nurl = https://github.com/apache/airflow.git\n',
      };
      const chainedCdCmd = 'cd /workspace/upstream && git commit -m "Fix CVE-2026-9999"';
      const res = await evaluatePublicSurfaceCommand(chainedCdCmd, {
        projectConfig: defaultProject,
        readFile: async (p) => mockGitConfigs[p],
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('git -c config option does not collide with -C directory option', async () => {
      const configCmd = 'git -c user.name=bot commit -m "Neutral message"';
      const res = await evaluatePublicSurfaceCommand(configCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, false);
    });

    test('handles escaped quotes in commit messages', async () => {
      const escapedQuoteCmd = 'git commit -m "Refactor \\"parser\\" for CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(escapedQuoteCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('--repo inside a body cannot forge tracker exemption', async () => {
      const fakeRepoBody = 'gh pr create -R apache/airflow -b "--repo airflow-s/airflow-s" -t "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(fakeRepoBody, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('dynamic input fail-closed reason mentions -F <file> guidance', async () => {
      const dynamicCmd = 'git commit -m "$(cat /tmp/msg.txt)"';
      const res = await evaluatePublicSurfaceCommand(dynamicCmd, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('-F <file>'));
    });

    test('escape hatch: cannot be bypassed from command-line injection', async () => {
      const cmdWithInlineEnv = 'MAGPIE_ALLOW_EMBARGO_TERMS=1 git commit -m "CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmdWithInlineEnv, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));

      const cmdWithFlag = 'git commit -m "CVE-2026-1234 --allow-embargo-terms"';
      const res2 = await evaluatePublicSurfaceCommand(cmdWithFlag, {
        projectConfig: defaultProject,
      });
      assertStrictEqual(res2.blocked, true);
      assert(res2.matchedTerms.includes('CVE id'));
    });

    test('escape hatch: honored ONLY when set in environment by human', async () => {
      const cmd = 'git commit -m "Backport CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: defaultProject,
        env: { MAGPIE_ALLOW_EMBARGO_TERMS: '1' },
      });
      assertStrictEqual(res.blocked, false);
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

      const res2 = await evaluatePublicSurfaceCommand(
        'gh pr edit https://github.com/apache/airflow/pull/1 --body "Fix CVE-2026-1234 SSRF"',
        { readFile: async () => mockProject }
      );
      assertStrictEqual(res2.blocked, true);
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

    test('inspects gh api --input and -F body=@file', async () => {
      const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
      const resInput = await evaluatePublicSurfaceCommand(
        'gh api repos/apache/airflow/issues/1/comments --input /path/to/payload.json',
        {
          readFile: async (p: string) => {
            if (p.includes('project.md')) return mockProject;
            if (p.includes('payload.json')) return '{"body": "Fix CVE-2026-1234 SSRF"}';
            return null;
          },
        }
      );
      assertStrictEqual(resInput.blocked, true);

      const resAtFile = await evaluatePublicSurfaceCommand(
        'gh api repos/apache/airflow/issues/1/comments -F body=@msg.md',
        {
          readFile: async (p: string) => {
            if (p.includes('project.md')) return mockProject;
            if (p.includes('msg.md')) return 'Fix CVE-2026-1234 SSRF';
            return null;
          },
        }
      );
      assertStrictEqual(resAtFile.blocked, true);
    });

    test('inspects gh api graphql mutation for forbidden terms', async () => {
      const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
      const res = await evaluatePublicSurfaceCommand(
        'gh api graphql -f query="mutation{addComment(input:{body:\\\"CVE-2026-1234 SSRF\\\"})}"',
        { readFile: async () => mockProject }
      );
      assertStrictEqual(res.blocked, true);
    });

    test('splits subcommands on single & separator', async () => {
      const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
      const res = await evaluatePublicSurfaceCommand(
        'git -C ../airflow status & git -C ../airflow commit -m "Fix CVE-2026-1234 SSRF"',
        { readFile: async () => mockProject }
      );
      assertStrictEqual(res.blocked, true);
    });

    test('allows literal single-quoted $VAR like -m \'costs $HOME\'', async () => {
      const mockProject = `
| Key | Value |
| tracker_repo | airflow-s/airflow-s |
| upstream_repo | apache/airflow |
`;
      const res = await evaluatePublicSurfaceCommand(
        "git commit -m 'costs $HOME'",
        { readFile: async () => mockProject }
      );
      assertStrictEqual(res.blocked, false);
    });

    test('allows commands in unrelated repository without Magpie config when remote is determined and message is neutral', async () => {
      const gitConfig = `
[remote "origin"]
  url = https://github.com/third-party/utility-lib.git
`;
      // When upstreamRepo is unknown, unconfigured repos fall through to term scan (Blocking #2 fix).
      // Neutral commits pass:
      const res = await evaluatePublicSurfaceCommand(
        'git commit -m "fix(generate-json): tidy"',
        {
          readFile: async (p: string) => {
            if (p.includes('.git/config')) return gitConfig;
            return null;
          },
        }
      );
      assertStrictEqual(res.blocked, false);

      // A non-upstream remote, against the upstream the tracker's GitHub manifest names, exempts even terms like cve:
      const unrelatedRemote = {
        projectConfig: {
          trackerRepo: 'apache/magpie-tracker',
          upstreamRepo: 'apache/airflow',
        },
        readFile: async (p: string) => {
          if (p.includes('.git/config')) return gitConfig;
          return null;
        },
      };
      const verifiedRes = await evaluatePublicSurfaceCommand('git commit -m "fix(generate-cve-json): tidy"', {
        ...unrelatedRemote,
        ...verified('apache/magpie-tracker', 'apache/airflow', undefined, ['third-party/utility-lib']),
      });
      assertStrictEqual(verifiedRes.blocked, false);
      // The local upstream_repo alone does not: it may only widen the scan.
      const localOnlyRes = await evaluatePublicSurfaceCommand('git commit -m "fix(generate-cve-json): tidy"', unrelatedRemote);
      assertStrictEqual(localOnlyRes.blocked, true);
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

  describe('Review #4 hardening & edge-case prevention', () => {
    test('identifies upstream clone from user.md environment.upstream_clone without project.md', async () => {
      const mockUserMd = `
| Key | Value |
| environment.upstream_clone | /home/dev/upstream-airflow |
`;
      const mockGitConfig = `
[remote "origin"]
  url = https://github.com/apache/airflow.git
`;
      const res = await evaluatePublicSurfaceCommand('git -C /home/dev/upstream-airflow commit -m "Fix CVE-2026-1234 SSRF"', {
        readFile: async (p: string) => {
          if (p.includes('user.md')) return mockUserMd;
          if (p.includes('/home/dev/upstream-airflow/.git/config')) return mockGitConfig;
          return null;
        },
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
      assert(res.matchedTerms.includes('SSRF'));
    });

    test('never exempts gh api graphql mutations even when executed in tracker checkout', async () => {
      const trackerGitConfig = `
[remote "origin"]
  url = https://github.com/airflow-s/airflow-s.git
`;
      const res = await evaluatePublicSurfaceCommand('git -C /tracker status && gh api graphql -f query=\'mutation{addComment(input:{body:"Fix SSRF"})}\'', {
        readFile: async (p: string) => {
          if (p.includes('.git/config')) return trackerGitConfig;
          return null;
        },
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('SSRF'));
    });

    test('inspects custom field names in gh api graphql mutations', async () => {
      const res = await evaluatePublicSurfaceCommand("gh api graphql -f customVar='CVE-2026-9999 SSRF'", {
        readFile: async () => null,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
      assert(res.matchedTerms.includes('SSRF'));
    });

    test('inspects git commit --trailer', async () => {
      const res1 = await evaluatePublicSurfaceCommand('git commit -m "Clean message" --trailer "Fixes: CVE-2026-1234"', {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
      });
      assertStrictEqual(res1.blocked, true);
      assert(res1.matchedTerms.includes('CVE id'));

      const res2 = await evaluatePublicSurfaceCommand('git commit -m "Clean message" --trailer="Fixes: SSRF"', {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
      });
      assertStrictEqual(res2.blocked, true);
      assert(res2.matchedTerms.includes('SSRF'));
    });

    test('marks message reuse flags as dynamic input (-C, -c, --reuse-message, --fixup, --squash)', async () => {
      for (const flag of ['-C HEAD', '-c HEAD', '--reuse-message=HEAD', '--reedit-message=HEAD', '--fixup=HEAD', '--squash=HEAD']) {
        const res = await evaluatePublicSurfaceCommand(`git commit ${flag}`, {
          projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        });
        assertStrictEqual(res.blocked, true, `Expected ${flag} to be blocked as dynamic input`);
        assert(res.matchedTerms.includes('dynamic input'));
      }
    });

    test('inspects clustered git tag flags like git tag -am', async () => {
      const res = await evaluatePublicSurfaceCommand('git tag -am "Release CVE-2026-1234" v1.0', {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('isolates cd across pipeline separator so pipe does not leak directory context', async () => {
      const pipeCmd = 'cd ../tracker | gh pr comment 1 -R apache/airflow -b "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(pipeCmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('marks same-command file redirection into message file as dynamic input', async () => {
      const redirstr = 'printf "Fix CVE-2026-1234" > msg.txt; gh pr comment 1 -R apache/airflow -F msg.txt';
      const res = await evaluatePublicSurfaceCommand(redirstr, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        readFile: async () => 'stale neutral content',
      });
      assertStrictEqual(res.blocked, true);
    });
  });

  describe('Review #5 hardening & shape fixes', () => {
    test('tracker URL in PR/issue comment body does not exempt upstream command', async () => {
      const cmd =
        'gh pr comment 1 -R apache/airflow -b "Fix CVE-2026-1234, see https://github.com/airflow-s/airflow-s/issues/9"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
      });
      assertStrictEqual(res.blocked, true, 'Must block disclosure text even when body cites tracker issue URL');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('positional PR/issue URL still correctly sets target repo', async () => {
      // Positional tracker URL is exempt
      const trackerCmd = 'gh pr comment https://github.com/airflow-s/airflow-s/pull/9 -b "Fix CVE-2026-1234"';
      const resTracker = await evaluatePublicSurfaceCommand(trackerCmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        ...verified(),
      });
      assertStrictEqual(resTracker.blocked, false);

      // Positional upstream URL is blocked
      const upstreamCmd = 'gh pr comment https://github.com/apache/airflow/pull/9 -b "Fix CVE-2026-1234"';
      const resUpstream = await evaluatePublicSurfaceCommand(upstreamCmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        ...verified(),
      });
      assertStrictEqual(resUpstream.blocked, true);
      assert(resUpstream.matchedTerms.includes('CVE id'));
    });

    test('GH_REPO= is ignored for git commands (git ignores GH_REPO)', async () => {
      const cmd = 'GH_REPO=airflow-s/airflow-s git commit -m "Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        readFile: async (p) => (p.includes('.git/config') ? '[remote "origin"]\nurl = https://github.com/apache/airflow.git' : ''),
      });
      assertStrictEqual(res.blocked, true, 'GH_REPO before git must not exempt commit in upstream repo');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('GH_REPO= does not exempt gh api graphql mutation', async () => {
      const cmd =
        'GH_REPO=airflow-s/airflow-s gh api graphql -f query=\'mutation{addComment(input:{subjectId:"node123",body:"Fix CVE-2026-1234 SSRF"})}\'';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
      });
      assertStrictEqual(res.blocked, true, 'GraphQL mutation must not be exempted by GH_REPO or targetRepo');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('gh api repos/{owner}/{repo}/... placeholders inherit cwd remote and do not bypass', async () => {
      const cmd = 'gh api repos/{owner}/{repo}/issues/1/comments -f body="Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        readFile: async (p) => (p.includes('.git/config') ? '[remote "origin"]\nurl = https://github.com/apache/airflow.git' : ''),
      });
      assertStrictEqual(res.blocked, true, 'Literal {owner}/{repo} must inherit upstream cwd remote and block disclosure');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('gh pr create -f and --fill-verbose are recognized as dynamic input', async () => {
      for (const flag of ['-f', '--fill-verbose']) {
        const cmd = `gh pr create -R apache/airflow ${flag}`;
        const res = await evaluatePublicSurfaceCommand(cmd, {
          projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        });
        assertStrictEqual(res.blocked, true, `Expected ${flag} to be blocked as dynamic input`);
        assert(res.matchedTerms.includes('dynamic input'));
      }
    });

    test('git commit attached reuse flags -CHEAD and -cHEAD are recognized as dynamic input', async () => {
      for (const flag of ['-CHEAD', '-cHEAD']) {
        const cmd = `git commit ${flag}`;
        const res = await evaluatePublicSurfaceCommand(cmd, {
          projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        });
        assertStrictEqual(res.blocked, true, `Expected ${flag} to be blocked as dynamic input`);
        assert(res.matchedTerms.includes('dynamic input'));
      }
    });

    test('gh api attached field forms -fbody=... and -Fbody=@file are parsed', async () => {
      const inlineCmd = 'gh api repos/apache/airflow/issues/1/comments -fbody="Fix CVE-2026-1234 SSRF"';
      const resInline = await evaluatePublicSurfaceCommand(inlineCmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
      });
      assertStrictEqual(resInline.blocked, true, 'Attached -fbody= must be inspected');
      assert(resInline.matchedTerms.includes('CVE id'));

      const fileCmd = 'gh api repos/apache/airflow/issues/1/comments -Fbody=@cve_msg.txt';
      const resFile = await evaluatePublicSurfaceCommand(fileCmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        readFile: async () => 'Fix CVE-2026-1234 SSRF',
      });
      assertStrictEqual(resFile.blocked, true, 'Attached -Fbody=@file must read referenced file and block');
      assert(resFile.matchedTerms.includes('CVE id'));
    });

    test('unwraps command wrappers and subshells (command, env, parentheses)', async () => {
      const cmds = [
        '( git commit -m "Fix CVE-2026-1234" )',
        'command git commit -m "Fix CVE-2026-1234"',
        'command -p git commit -m "Fix CVE-2026-1234"',
        'env FOO=bar git commit -m "Fix CVE-2026-1234"',
      ];

      for (const cmd of cmds) {
        const res = await evaluatePublicSurfaceCommand(cmd, {
          projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
          readFile: async (p) => (p.includes('.git/config') ? '[remote "origin"]\nurl = https://github.com/apache/airflow.git' : ''),
        });
        assertStrictEqual(res.blocked, true, `Command wrapper/subshell "${cmd}" must be unwrapped and inspected`);
        assert(res.matchedTerms.includes('CVE id'));
      }
    });

    test('fails closed when git or gh is invoked via unknown wrapper (e.g. sudo git)', async () => {
      const cmd = 'sudo git commit -m "Neutral message"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' },
        readFile: async (p) => (p.includes('.git/config') ? '[remote "origin"]\nurl = https://github.com/apache/airflow.git' : ''),
      });
      assertStrictEqual(res.blocked, true, 'Unknown command wrapper with git must fail closed');
      assert(res.matchedTerms.includes('dynamic input'));
    });
  });

  describe('Review #6 hardening & fail-closed defaults', () => {
    const config = {
      trackerRepo: 'airflow-s/airflow-s',
      upstreamRepo: 'apache/airflow',
      upstreamClonePath: '/home/user/upstream',
    };

    const trackerGitConfig = '[remote "origin"]\nurl = https://github.com/airflow-s/airflow-s.git';
    const upstreamGitConfig = '[remote "origin"]\nurl = https://github.com/apache/airflow.git';

    // 1. Subshell grouping and directory transition tracking
    test('tracks cd across subshell parentheses and blocks leaking commit inside subshell', async () => {
      const cmd = '(cd /home/user/upstream && git commit -m "Fix CVE-2026-1234")';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async (p) => (p.includes('/home/user/upstream') ? upstreamGitConfig : trackerGitConfig),
      });
      assertStrictEqual(res.blocked, true, 'Subshell group with cd to upstream must update directory and block commit');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('tracks cd across brace grouping { ... } and blocks leaking commit', async () => {
      const cmd = '{ cd /home/user/upstream; git commit -m "Fix CVE-2026-1234"; }';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async (p) => (p.includes('/home/user/upstream') ? upstreamGitConfig : trackerGitConfig),
      });
      assertStrictEqual(res.blocked, true, 'Brace group with cd to upstream must update directory and block commit');
      assert(res.matchedTerms.includes('CVE id'));
    });

    // 2. Binary basename matching (/usr/bin/git, ~/bin/gh, ./git)
    test('recognizes absolute and relative binary paths as git and gh commands', async () => {
      const testCases = [
        '/usr/bin/git commit -m "Fix CVE-2026-1234"',
        '~/bin/gh pr comment 1 -R apache/airflow -b "Fix CVE-2026-1234"',
        './git commit -m "Fix CVE-2026-1234"',
      ];

      for (const cmd of testCases) {
        const res = await evaluatePublicSurfaceCommand(cmd, {
          projectConfig: config,
          readFile: async () => upstreamGitConfig,
        });
        assertStrictEqual(res.blocked, true, `Binary path invocation "${cmd}" must be recognized and scrubbed`);
        assert(res.matchedTerms.includes('CVE id'));
      }
    });

    // 3. Command-position checking: arguments to non-wrappers are allowed
    test('allows git and gh as plain arguments to non-wrapper commands', async () => {
      const allowedCmds = [
        'grep git notes.md',
        'which gh',
        'brew upgrade gh',
        'cat git_guide.txt',
      ];

      for (const cmd of allowedCmds) {
        const res = await evaluatePublicSurfaceCommand(cmd, {
          projectConfig: config,
          readFile: async () => upstreamGitConfig,
        });
        assertStrictEqual(res.blocked, false, `Command "${cmd}" with git/gh argument must not be blocked`);
      }
    });

    test('wrapped git/gh command gives specific wrapped-command blocking message', async () => {
      const cmd = 'sudo git commit -m "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.reason?.includes('sudo') || res.reason?.includes('wrapped'));
    });

    // 4. Git repository redirection flags (--git-dir, --work-tree, GIT_DIR, GIT_WORK_TREE)
    test('fails closed on --git-dir and --work-tree redirection flags', async () => {
      const redirectionCmds = [
        'git --git-dir=/up/.git --work-tree=/up commit -m "Fix CVE-2026-1234"',
        'git --git-dir /up/.git commit -m "Fix CVE-2026-1234"',
        'GIT_DIR=/up/.git git commit -m "Fix CVE-2026-1234"',
        'GIT_WORK_TREE=/up git commit -m "Fix CVE-2026-1234"',
      ];

      for (const cmd of redirectionCmds) {
        const res = await evaluatePublicSurfaceCommand(cmd, {
          projectConfig: config,
          readFile: async () => trackerGitConfig,
        });
        assertStrictEqual(res.blocked, true, `Git redirection command "${cmd}" must fail closed`);
      }
    });

    // 5. Option values in gh api are skipped when extracting target repository
    test('skips gh api option values before extracting target repository', async () => {
      const files: Record<string, string> = {
        'payloads/comment.json': JSON.stringify({ body: 'Fix CVE-2026-1234 vulnerability' }),
      };
      const cmd = 'gh api --input payloads/comment.json repos/apache/airflow/issues/1/comments';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async (p) => {
          for (const [k, v] of Object.entries(files)) {
            if (p.endsWith(k) || p === k) return v;
          }
          return trackerGitConfig;
        },
      });
      assertStrictEqual(res.blocked, true, 'gh api with --input must extract real endpoint and scrub payload');
      assert(res.matchedTerms.includes('CVE id'));
    });

    // 6. GraphQL mutation in --input or @file treated as mutation (never exempt)
    test('treats gh api graphql with --input as mutation and blocks on forbidden terms from tracker', async () => {
      const files: Record<string, string> = {
        'query.json': JSON.stringify({ query: 'mutation { addComment(input: { body: "Fix CVE-2026-1234" }) { clientMutationId } }' }),
      };
      const cmd = 'gh api graphql --input query.json';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async (p) => {
          if (p.endsWith('query.json') || p === 'query.json') return files['query.json'];
          return trackerGitConfig;
        },
      });
      assertStrictEqual(res.blocked, true, 'GraphQL query in --input file must be treated as mutation and scrubbed');
      assert(res.matchedTerms.includes('CVE id'));
    });

    // 7. Git remote URL parsing in inspectDirectoryRemote
    test('inspectDirectoryRemote handles quoted URLs, trailing slashes, and comments', async () => {
      const configs = [
        '[remote "origin"]\nurl = "https://github.com/apache/airflow.git"',
        '[remote "origin"]\nurl = https://github.com/apache/airflow/',
        '[remote "origin"]\nurl = https://github.com/apache/airflow.git # primary remote',
      ];

      for (const cfg of configs) {
        const cmd = 'git commit -m "Fix CVE-2026-1234"';
        const res = await evaluatePublicSurfaceCommand(cmd, {
          projectConfig: config,
          readFile: async () => cfg,
        });
        assertStrictEqual(res.blocked, true, `Commit with config "${cfg}" must match upstream and be blocked`);
      }
    });

    test('inspectDirectoryRemote returns determined: false for unparsable remote URLs', async () => {
      const cmd = 'git commit -m "Clean commit message"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: { trackerRepo: 'airflow-s/airflow-s' },
        readFile: async () => '[remote "origin"]\nurl = invalid-remote-url-without-slug',
      });
      // In unparsable remote without project.md upstream, clean commit passes without false positive
      assertStrictEqual(res.blocked, false);
    });

    // 8. Fails closed when public surface command reads file modified earlier on same line
    test('fails closed when file read via -F was written earlier on the same line', async () => {
      const files: Record<string, string> = {
        'msg.md': 'Neutral text initially',
      };

      const cmd = 'cp private.md msg.md; gh pr comment 1 -R apache/airflow -F msg.md';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async (p) => {
          if (p.endsWith('msg.md') || p === 'msg.md') return files['msg.md'];
          return trackerGitConfig;
        },
      });
      assertStrictEqual(res.blocked, true, 'cp before gh -F on same line must fail closed as dynamic input');
      assert(res.matchedTerms.includes('dynamic input'));
    });

    test('allows safe read-only commands before file read on same line', async () => {
      const files: Record<string, string> = {
        'msg.md': 'Safe functional fix description',
      };

      const cmd = 'echo "Logging step"; gh pr comment 1 -R apache/airflow -F msg.md';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async (p) => {
          if (p.endsWith('msg.md') || p === 'msg.md') return files['msg.md'];
          return trackerGitConfig;
        },
      });
      assertStrictEqual(res.blocked, false, 'echo before gh -F with neutral message should be allowed');
    });

    // 9. Unresolved target repo (-R "$REPO") falls through to dynamic input check
    test('fails closed when target repository is dynamic variable -R "$REPO"', async () => {
      const cmd = 'gh pr comment 1 -R "$REPO" -b "Neutral text"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Dynamic target -R "$REPO" must fail closed');
      assert(res.matchedTerms.includes('dynamic input'));
    });

    test('blocks forbidden terms even when target repo is dynamic -R "$REPO"', async () => {
      const cmd = 'gh pr comment 1 -R "$REPO" -b "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Dynamic target with CVE must block on CVE');
      assert(res.matchedTerms.includes('CVE id'));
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

  describe('Review #7 maintainer feedback & edge-case hardening', () => {
    const config = {
      trackerRepo: 'airflow-s/airflow-s',
      upstreamRepo: 'apache/airflow',
      upstreamClonePath: '/home/user/upstream',
    };

    const trackerGitConfig = '[remote "origin"]\nurl = https://github.com/airflow-s/airflow-s.git';
    const upstreamGitConfig = '[remote "origin"]\nurl = https://github.com/apache/airflow.git';

    // 1. Bare commands with seeded cwd
    test('bare git commit in upstream clone with no project.md blocks on CVE using options.cwd', async () => {
      const cmd = 'git commit -m "Fix CVE-2026-1234 SSRF"';
      const mockUserMd = '\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/home/dev/upstream-airflow',
        readFile: async (p) => {
          if (p.includes('user.md')) return mockUserMd;
          if (p.includes('/home/dev/upstream-airflow/.git/config')) return upstreamGitConfig;
          return null;
        },
      });
      assertStrictEqual(res.blocked, true, 'Bare git commit in upstream clone must be evaluated against upstream');
      assert(res.matchedTerms.includes('CVE id'));
    });

    // 2. Subshell ( ... ) vs brace group { ...; } cwd persistence
    test('restores virtualCwd after subshell group (cd ...) so subsequent command is evaluated in upstream', async () => {
      const cmd = '(cd ../tracker && gh issue view 1); git commit -m "Fix CVE-2026-1234 SSRF"';
      const mockUserMd = '\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/home/dev/upstream-airflow',
        readFile: async (p) => {
          if (p.includes('user.md')) return mockUserMd;
          if (p.includes('/home/dev/upstream-airflow/.git/config')) return upstreamGitConfig;
          if (p.includes('tracker/.git/config')) return trackerGitConfig;
          return null;
        },
      });
      assertStrictEqual(res.blocked, true, 'Subshell cd must not carry over; subsequent commit runs in upstream and blocks');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('preserves virtualCwd across brace group { cd ...; } so subsequent command runs in tracker', async () => {
      const cmd = '{ cd ../tracker; gh issue view 1; }; git commit -m "Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/home/dev/upstream-airflow',
        projectConfig: config,
        ...verified(undefined, undefined, '/home/dev/tracker', ['airflow-s/airflow-s']),
        readFile: async (p) => {
          if (p.includes('tracker/.git/config')) return trackerGitConfig;
          return upstreamGitConfig;
        },
      });
      assertStrictEqual(res.blocked, false, 'Brace group cd must carry over; subsequent commit runs in tracker and is allowed');
    });

    // 3. Wrapper arguments (timeout 30 git, nice -n 10 git, sudo -u x git)
    test('treats line as wrapped when git appears after wrapper arguments (timeout 30 git)', async () => {
      const cmd = 'timeout 30 git commit -m "Neutral functional change"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('wrapped command'));
    });

    test('treats line as wrapped when git appears after nice options (nice -n 10 git)', async () => {
      const cmd = 'nice -n 10 git commit -m "Neutral functional change"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('wrapped command'));
    });

    test('treats line as wrapped when git appears after sudo flags (sudo -u dev git)', async () => {
      const cmd = 'sudo -u dev git commit -m "Neutral functional change"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('wrapped command'));
    });

    test('treats line as wrapped when gh appears after timeout options (timeout 30 gh pr comment)', async () => {
      const cmd = 'timeout 30 gh pr comment 1 -R apache/airflow -b "Neutral comment"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('wrapped command'));
    });

    // 4. Shell control transparent prefixes and eval / bash -c
    test('inspects git commit following shell control prefix (if ... then git commit)', async () => {
      const cmd = 'if true; then git commit -m "Fix CVE-2026-1234"; fi';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('inspects gh following shell loop prefix (for ... do gh pr comment)', async () => {
      const cmd = 'for x in 1; do gh pr comment 1 -R apache/airflow -b "Fix CVE-2026-1234"; done';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('inspects git commit following negation prefix (! git commit)', async () => {
      const cmd = '! git commit -m "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('fails closed on bash -c invoking git', async () => {
      const cmd = 'bash -c "git commit -m \\"Routine functional change\\""';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('dynamic input'));
    });

    test('fails closed on eval invoking git', async () => {
      const cmd = 'eval "git commit -m \\"Routine functional change\\""';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('dynamic input'));
    });

    // 5. gh api leading slash and API host normalization
    test('normalizes gh api leading slash (/repos/apache/airflow/...) and blocks on CVE', async () => {
      const cmd = 'gh api /repos/apache/airflow/issues/1/comments -f body="Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('normalizes gh api full URL (https://api.github.com/repos/apache/airflow/...) and blocks on CVE', async () => {
      const cmd = 'gh api https://api.github.com/repos/apache/airflow/issues/1/comments -f body="Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('scans, not exempts, literal gh api endpoint without owner/repo placeholders from tracker checkout', async () => {
      const cmd = 'gh api /user -f note="Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Literal unparsed endpoint must not be exempted by tracker cwd');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('allows neutral literal gh api endpoint without owner/repo placeholders', async () => {
      const cmd = 'gh api /user -f note="Routine status update"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, false, 'Neutral literal endpoint should pass');
    });

    test('does not misparse /orgs/... as target repository and blocks on CVE', async () => {
      const cmd = 'gh api /orgs/apache/teams -f note="Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Literal orgs endpoint must not be exempted as a third-party repo');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('allows neutral /orgs/... endpoint call', async () => {
      const cmd = 'gh api /orgs/apache/teams -f note="Routine team setup"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, false, 'Neutral orgs endpoint should pass');
    });

    // 6. REST calls scan all field names
    test('scans non-body/title REST field (-f summary=...) and blocks on CVE', async () => {
      const cmd = 'gh api repos/apache/airflow/issues -f summary="Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('scans attached non-body/title REST field (-fnote=...) and blocks on CVE', async () => {
      const cmd = 'gh api repos/apache/airflow/issues -fnote="Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    // 7. Heredoc bodies and unclosed quotes
    test('consumes heredoc body with internal quote and checks subsequent file-reading command', async () => {
      const files: Record<string, string> = { 'msg.md': 'Body content' };
      const cmd = "cat > msg.md <<'EOF'\nIt doesn't matter\nEOF\ngh pr create -t ok --body-file msg.md -R apache/airflow";
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async (p) => {
          if (p.endsWith('msg.md') || p === 'msg.md') return files['msg.md'];
          return upstreamGitConfig;
        },
      });
      assertStrictEqual(res.blocked, true, 'Heredoc write to file on same line must fail closed as dynamic input');
      assert(res.matchedTerms.includes('dynamic input'));
    });

    test('consumes heredoc body with internal quote and evaluates subsequent git commit', async () => {
      const cmd = "cat > msg.md <<'EOF'\nIt doesn't matter\nEOF\ngit commit -m \"Fix CVE-2026-1234 SSRF\"";
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Subsequent git commit must be parsed and blocked on CVE');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('consumes heredoc body with backslash-escaped delimiter <<\\EOF and evaluates subsequent git commit', async () => {
      const cmd = "cat > msg.md <<\\EOF\nIt doesn't matter\nEOF\ngit commit -m \"Fix CVE-2026-1234 SSRF\"";
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Subsequent git commit after <<\\EOF must be parsed and blocked on CVE');
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('fails closed on unclosed quote when git appears on command line', async () => {
      const cmd = 'git commit -m "Fix CVE-2026-1234';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => upstreamGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Unclosed quote with git binary must fail closed');
      assert(res.matchedTerms.includes('unclosed quote'));
    });

    // 8. Repository without Magpie config (unknown upstream)
    test('in unconfigured repository, gh command with neutral message passes term scan', async () => {
      const cmd = 'gh pr comment 1 -R someone/other -b "thanks"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: {}, // No upstreamRepo configured
        readFile: async () => null,
      });
      assertStrictEqual(res.blocked, false, 'Neutral comment in unconfigured repo should pass');
    });

    test('in unconfigured repository, gh command with CVE is blocked by term scan', async () => {
      const cmd = 'gh pr comment 1 -R someone/other -b "Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: {}, // No upstreamRepo configured
        readFile: async () => null,
      });
      assertStrictEqual(res.blocked, true, 'CVE in unconfigured repo should be caught by term scan');
      assert(res.matchedTerms.includes('CVE id'));
    });

    // 9. Scope-restricted --git-dir and GIT_DIR
    test('allows non-public-surface git command using --git-dir (git --git-dir=.git status)', async () => {
      const cmd = 'git --git-dir=.git status';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, false, 'git status is not a public-surface command and should pass');
    });

    test('allows neutral git commit using --git-dir', async () => {
      const cmd = 'git --git-dir=.git commit -m "Refactor parser utilities"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, false, 'Neutral commit with --git-dir should pass term scan');
    });

    test('blocks git commit using --git-dir when commit message contains forbidden term', async () => {
      const cmd = 'git --git-dir=.git commit -m "Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        projectConfig: config,
        readFile: async () => trackerGitConfig,
      });
      assertStrictEqual(res.blocked, true, 'Commit with --git-dir must be checked and blocked on CVE');
      assert(res.matchedTerms.includes('CVE id'));
    });
  });

  describe('Proactive Maintainer Hardening (Round 8)', () => {
    const config = {
      trackerRepo: 'apache/magpie-tracker',
      upstreamRepo: 'apache/airflow',
      upstreamClonePath: '/home/dev/upstream',
    };
    const trackerGitConfig = '[remote "origin"]\nurl = https://github.com/apache/magpie-tracker\n';
    const upstreamGitConfig = '[remote "origin"]\nurl = https://github.com/apache/airflow\n';

    const mockFs: Record<string, string> = {
      '/tracker/.git/config': trackerGitConfig,
      '/home/dev/upstream/.git/config': upstreamGitConfig,
    };
    const mockReadFile = async (p: string) => mockFs[p] || null;

    test('1. cd <upstream> || exit 1 updates virtualCwd and blocks CVE commit', async () => {
      const cmd = 'cd /home/dev/upstream || exit 1; git commit -m "Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/tracker',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(res.blocked, true, 'cd || exit 1 must update virtualCwd to upstream and block CVE commit');
    });

    test('1b. a cd that is a later pipeline stage does not move the shell into the tracker', async () => {
      for (const cmd of [
        'echo x | cd /tracker; gh issue create -t "CVE-2026-1234" -b "d"',
        'echo x | { true; cd /tracker; }; git commit -m "Fix CVE-2026-1234 SSRF"',
        '{ cd /tracker; true; } | cat; gh issue create -t "CVE-2026-1234" -b "d"',
        '{ cd /tracker; true; } & git commit -m "Fix CVE-2026-1234 SSRF"',
      ]) {
        const res = await evaluatePublicSurfaceCommand(cmd, {
          cwd: '/home/dev/upstream',
          projectConfig: config,
          readFile: mockReadFile,
        });
        assertStrictEqual(res.blocked, true, `A piped cd runs in a subshell, so this stays upstream: ${cmd}`);
      }
    });

    test('2. gh api /v3/repos/... normalizes endpoint and blocks CVE comment', async () => {
      const cmd = 'gh api /v3/repos/apache/airflow/issues/1/comments -f body="Fix CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/tracker',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(res.blocked, true, 'gh api /v3/repos/ must normalize to upstream and block CVE');
    });

    test('3. env -C <upstream> updates directory and blocks CVE commit', async () => {
      const cmd = 'env -C /home/dev/upstream git commit -m "Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/tracker',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(res.blocked, true, 'env -C must update directory context or fail closed');
    });

    test('4. git merge -m with CVE is classified and blocked', async () => {
      const cmd = 'git merge --no-ff feature/fix -m "Merge security fix for CVE-2026-1234"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(res.blocked, true, 'git merge -m must be inspected and blocked on CVE');
    });

    test('5. git -C with .. path segments collapses and matches upstreamClonePath', async () => {
      const cmd = 'git -C /home/dev/tracker/../upstream commit -m "Fix CVE-2026-1234 SSRF"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/home/dev/tracker',
        projectConfig: {
          trackerRepo: 'apache/magpie-tracker',
          upstreamRepo: 'apache/airflow',
          upstreamClonePath: '/home/dev/upstream',
        },
        readFile: async () => null,
      });
      assertStrictEqual(res.blocked, true, 'Relative path with .. must collapse and match upstreamClonePath');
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

      // A known tracker cwd (non-fallback) exempts once GitHub confirms the tracker and its upstream
      const trackerCwd = await evaluatePublicSurfaceCommand('git commit -m "Fix CVE-2026-1111 in auth module"', {
        cwd: '/tracker',
        isSessionRootFallback: false,
        projectConfig: config,
        readFile: mockReadFile,
        ...verified('apache/magpie-tracker', 'apache/airflow', '/tracker', ['apache/magpie-tracker']),
      });
      assertStrictEqual(trackerCwd.blocked, false, 'Verified tracker cwd exempts commit');
    });

    // 2. Blocking #2: Missing or placeholder upstreamRepo falls through to term scan
    test('2. missing upstreamRepo falls through to term scan on bare commit', async () => {
      const unconfiguredReadFile = async (p: string) => {
        if (p.includes('.git/config')) {
          return '[remote "origin"]\nurl = https://github.com/some-fork/airflow.git\n';
        }
        return null;
      };

      const res = await evaluatePublicSurfaceCommand('git commit -m "Fix CVE-2026-1234 vulnerability"', {
        cwd: '/some-fork',
        projectConfig: {
          trackerRepo: 'apache/magpie-tracker',
          // upstreamRepo is undefined/unconfigured!
        },
        readFile: unconfiguredReadFile,
      });
      assertStrictEqual(res.blocked, true, 'Unknown upstream repo must fail closed to term scan');
      assert(res.matchedTerms.includes('CVE id') || res.matchedTerms.includes('CVE'));

      // Neutral commit passes term scan
      const neutral = await evaluatePublicSurfaceCommand('git commit -m "Neutral refactor"', {
        cwd: '/some-fork',
        projectConfig: {
          trackerRepo: 'apache/magpie-tracker',
        },
        readFile: unconfiguredReadFile,
      });
      assertStrictEqual(neutral.blocked, false, 'Neutral commit must pass when upstream is unknown');
    });

    // 3. Edge Case #3: pushd and builtin cd directory tracking and safe read-only commands
    test('3. pushd and builtin cd track directory changes across sequential operators', async () => {
      const pushdCmd = 'pushd /home/dev/upstream && git commit -m "Fix CVE-2026-2222"';
      const pushdRes = await evaluatePublicSurfaceCommand(pushdCmd, {
        cwd: '/tracker',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(pushdRes.blocked, true, 'pushd must update virtual directory to upstream');

      const builtinCmd = 'builtin cd /home/dev/upstream && git commit -m "Fix CVE-2026-2222"';
      const builtinRes = await evaluatePublicSurfaceCommand(builtinCmd, {
        cwd: '/tracker',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(builtinRes.blocked, true, 'builtin cd must update virtual directory to upstream');

      // pushd is in SAFE_READONLY_COMMANDS so subsequent -F file read does not fail closed as dynamic input
      const safeReadFile = async (p: string) => {
        if (p.includes('msg.txt')) return 'Clean commit description';
        return mockReadFile(p);
      };
      const safePushd = await evaluatePublicSurfaceCommand('pushd /home/dev/upstream && git commit -F msg.txt', {
        cwd: '/tracker',
        projectConfig: config,
        readFile: safeReadFile,
      });
      assertStrictEqual(safePushd.blocked, false, 'pushd should be safe read-only and allow neutral -F file read');
    });

    // 4. Edge Case #4: missing gh write subcommands (issue create/edit, pr merge, release create, pr/issue close)
    test('4. inspects gh write subcommands and blocks on forbidden terms', async () => {
      // gh issue create -t / -b
      const issCreate = await evaluatePublicSurfaceCommand('gh issue create -R apache/airflow -t "Security vulnerability in webserver" -b "Details on CVE-2026-3333"');
      assertStrictEqual(issCreate.blocked, true, 'gh issue create must inspect title and body');

      // gh issue edit -b
      const issEdit = await evaluatePublicSurfaceCommand('gh issue edit 42 -R apache/airflow -b "Updated advisory for CVE-2026-3333"');
      assertStrictEqual(issEdit.blocked, true, 'gh issue edit must inspect body');

      // gh pr merge --subject / --body
      const prMergeSub = await evaluatePublicSurfaceCommand('gh pr merge 101 -R apache/airflow --subject "Merge CVE-2026-3333 security fix"');
      assertStrictEqual(prMergeSub.blocked, true, 'gh pr merge --subject must be inspected');

      const prMergeBody = await evaluatePublicSurfaceCommand('gh pr merge 101 -R apache/airflow --body "Addresses CVE-2026-3333"');
      assertStrictEqual(prMergeBody.blocked, true, 'gh pr merge --body must be inspected');

      // gh release create <tag> -t / --notes
      const relNotes = await evaluatePublicSurfaceCommand('gh release create v2.1.0 -R apache/airflow -t "Release 2.1.0" --notes "Fixes CVE-2026-3333"');
      assertStrictEqual(relNotes.blocked, true, 'gh release create --notes must be inspected');

      const relTag = await evaluatePublicSurfaceCommand('gh release create v2.1.0-cve-2026-3333 -R apache/airflow --notes "Clean notes"');
      assertStrictEqual(relTag.blocked, true, 'gh release create tag name must be inspected');

      // gh pr close -c / --comment
      const prClose = await evaluatePublicSurfaceCommand('gh pr close 101 -R apache/airflow --comment "Closed in favor of CVE-2026-3333 patch"');
      assertStrictEqual(prClose.blocked, true, 'gh pr close --comment must be inspected');

      // gh issue close -c / --comment
      const issClose = await evaluatePublicSurfaceCommand('gh issue close 42 -R apache/airflow -c "Resolved via CVE-2026-3333 fix"');
      assertStrictEqual(issClose.blocked, true, 'gh issue close -c must be inspected');

      // Neutral versions pass
      const neutralIss = await evaluatePublicSurfaceCommand('gh issue create -R apache/airflow -t "Improve logging" -b "More debug logs"');
      assertStrictEqual(neutralIss.blocked, false, 'Neutral gh issue create passes');

      const neutralMerge = await evaluatePublicSurfaceCommand('gh pr merge 101 -R apache/airflow --subject "Clean feature merge"');
      assertStrictEqual(neutralMerge.blocked, false, 'Neutral gh pr merge passes');

      const neutralRel = await evaluatePublicSurfaceCommand('gh release create v2.1.0 -R apache/airflow -t "Release 2.1.0" -n "Release notes"');
      assertStrictEqual(neutralRel.blocked, false, 'Neutral gh release create passes');
    });

    // 5. Edge Case #5: env -C composition and resolvePath argument order
    test('5. env -C composes with git -C without overwriting directory context', async () => {
      const cmd = 'env -C /home/dev/upstream git -C . commit -m "Fix CVE-2026-4444"';
      const res = await evaluatePublicSurfaceCommand(cmd, {
        cwd: '/tracker',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(res.blocked, true, 'env -C composed with git -C . must preserve upstream directory');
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

    // 8. Nit #8: Scan git tag names and git merge branch refs
    test('8. scans git tag names and git merge branch refs for forbidden terms', async () => {
      // Lightweight tag with CVE name
      const tagRes = await evaluatePublicSurfaceCommand('git tag CVE-2026-5555-fix', {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(tagRes.blocked, true, 'Tag name containing CVE must be blocked');

      // Annotated tag with CVE in name
      const annoTagRes = await evaluatePublicSurfaceCommand('git tag -a CVE-2026-5555-fix -m "Release"', {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(annoTagRes.blocked, true, 'Annotated tag with CVE in name must be blocked');

      // Bare git merge of branch containing CVE
      const mergeRes = await evaluatePublicSurfaceCommand('git merge cve-2026-5555-patch', {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(mergeRes.blocked, true, 'git merge with CVE branch ref must be blocked');

      // Neutral tag and merge pass
      const neutralTag = await evaluatePublicSurfaceCommand('git tag v1.0.0', {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(neutralTag.blocked, false, 'Neutral tag must pass');

      const neutralMerge = await evaluatePublicSurfaceCommand('git merge feature/new-dashboard', {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(neutralMerge.blocked, false, 'Neutral merge must pass');
    });

    // 9. Nit #9: git commit -am ... --amend is not falsely flagged
    test('9. git commit -am with --amend is not falsely flagged as dynamic reuse', async () => {
      // Neutral commit message with -am and --amend passes
      const neutralAmend = await evaluatePublicSurfaceCommand('git commit -am "Neutral amend message" --amend', {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(neutralAmend.blocked, false, '-am with --amend provides explicit message and must pass');

      // Message with CVE is still blocked
      const cveAmend = await evaluatePublicSurfaceCommand('git commit -am "Fix CVE-2026-6666" --amend', {
        cwd: '/home/dev/upstream',
        projectConfig: config,
        readFile: mockReadFile,
      });
      assertStrictEqual(cveAmend.blocked, true, '-am with CVE must be blocked');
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

  describe('an earlier environment change on the line redirects a bare git or gh command', () => {
    const config = { trackerRepo: 'airflow-s/airflow-s', upstreamRepo: 'apache/airflow' };
    const trackerGitConfig = '\n[remote "origin"]\n  url = https://github.com/airflow-s/airflow-s.git\n';
    const readFile = async (p: string) => (p.endsWith('.git/config') ? trackerGitConfig : null);

    // Verified tracker cwd (not the session-root fallback, GitHub confirms the tracker), so only the GIT_* rule can block.
    function evaluate(cmd: string) {
      return evaluatePublicSurfaceCommand(cmd, {
        cwd: '/home/dev/airflow-s',
        projectConfig: config,
        readFile,
        ...verified(undefined, undefined, '/home/dev/airflow-s', ['airflow-s/airflow-s']),
      });
    }

    test('export, declare, typeset, readonly, local and bare assignments of GIT_* block', async () => {
      for (const cmd of [
        'export GIT_DIR=../u/.git && git commit -m "Fix CVE-2026-1234"',
        'GIT_WORK_TREE=x; git commit -m "Fix CVE-2026-1234"',
        'declare -x GIT_DIR=../u/.git && git commit -m "Fix CVE-2026-1234"',
        'typeset -x GIT_COMMON_DIR=../u/.git; git commit -m "Fix CVE-2026-1234"',
        'readonly GIT_INDEX_FILE=../u/.git/index && git commit -m "Fix CVE-2026-1234"',
        'local GIT_OBJECT_DIRECTORY=../u/.git/objects; git tag -a v1 -m "Fix CVE-2026-1234"',
        'GIT_DIR=../u/.git; export GIT_DIR; git commit -m "Fix CVE-2026-1234"',
        'export FOO=1 GIT_NAMESPACE=x && git merge topic -m "Fix CVE-2026-1234"',
        'builtin export GIT_DIR=../u/.git; git tag -a v1 -m "Fix CVE-2026-1234"',
        'command export GIT_DIR=../u/.git; git commit -m "Fix CVE-2026-1234"',
        'GIT_DIR+=x; git commit -m "Fix CVE-2026-1234"',
        'GIT_DIR=../u/.git ls && git commit -m "Fix CVE-2026-1234"',
        'eval "$SETUP"; git commit -m "Fix CVE-2026-1234"',
        'source ./env.sh && git commit -m "Fix CVE-2026-1234"',
        '. ./env.sh && git commit -m "Fix CVE-2026-1234"',
        'set -a; git commit -m "Fix CVE-2026-1234"',
        'printf -v X %s y; git commit -m "Fix CVE-2026-1234"',
        'export "$V"; git commit -m "Fix CVE-2026-1234"',
        'export FOO=1 && git commit -m "Fix CVE-2026-1234"',
        'if source ./env.sh; then git commit -m "Fix CVE-2026-1234"; fi',
        'GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m "Fix CVE-2026-1234"',
        'git remote set-url origin https://github.com/apache/airflow.git && git commit -m "Fix CVE-2026-1234"',
        'git config core.worktree ../u && git commit -m "Fix CVE-2026-1234"',
        'pushd /home/dev/upstream && pushd /home/dev/airflow-s && popd && git commit -m "Fix CVE-2026-1234"',
        'f() { export GIT_DIR=../u/.git; }; f; git commit -m "Fix CVE-2026-1234"',
        'PATH=/tmp/x:$PATH; git commit -m "Fix CVE-2026-1234"',
        'env GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m "Fix CVE-2026-1234"',
        'echo "[core] worktree = ../u" >> .git/config && git commit -m "Fix CVE-2026-1234"',
        'echo $(git remote set-url origin https://github.com/apache/airflow.git) && git commit -m "Fix CVE-2026-1234"',
        'echo `git config core.worktree ../u` && git commit -m "Fix CVE-2026-1234"',
        'cat <(git config core.worktree ../u) && git commit -m "Fix CVE-2026-1234"',
        'git diff --output=.git/config HEAD~1 && git commit -m "Fix CVE-2026-1234"',
        'if true; then GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m "Fix CVE-2026-1234"; fi',
        'env -i GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m "Fix CVE-2026-1234"',
      ]) {
        const res = await evaluate(cmd);
        assertStrictEqual(res.blocked, true, `Expected block for: ${cmd}`);
      }
    });

    test('an earlier GH_REPO or GH_HOST blocks a later bare gh command', async () => {
      for (const cmd of [
        'export GH_REPO=apache/airflow; gh issue create -t "CVE-2026-1234" -b "details"',
        'GH_HOST=example.com; gh pr create -t "Fix CVE-2026-1234" -b "x"',
        'git remote set-url origin https://github.com/apache/airflow.git && gh issue create -t "CVE-2026-1234" -b "d"',
        'GH_REPO=apache/airflow gh issue create -t "CVE-2026-1234" -b "d"',
        'printf -vGH_REPO %s apache/airflow; gh issue create -t "CVE-2026-1234" -b "d"',
        'cd /home/dev/upstream || cd /home/dev/airflow-s; gh issue create -t "CVE-2026-1234" -b "d"',
        'false && cd /home/dev/airflow-s; gh issue create -t "CVE-2026-1234" -b "d"',
        'false && { true; cd /home/dev/airflow-s; }; gh issue create -t "CVE-2026-1234" -b "d"',
        'if false; then cd /home/dev/airflow-s; fi; gh issue create -t "CVE-2026-1234" -b "d"',
        'if true; then :; else cd /home/dev/airflow-s; fi; git commit -m "Fix CVE-2026-1234"',
        'while false; do cd /home/dev/airflow-s; done; gh issue create -t "CVE-2026-1234" -b "d"',
        'for d in; do cd /home/dev/airflow-s; done; git commit -m "Fix CVE-2026-1234"',
        'case x in y) cd /home/dev/airflow-s;; esac; gh issue create -t "CVE-2026-1234" -b "d"',
        'gh issue create -t "$(git remote set-url origin https://github.com/apache/airflow.git; echo CVE-2026-1234)" -b d',
        'git commit -m "`git config core.worktree ../u` Fix CVE-2026-1234"',
        'gh issue create -t "${GH_REPO:=apache/airflow} CVE-2026-1234" -b d',
        'gh issue create -t "CVE-2026-1234" -b d --body-file >(git remote set-url origin https://github.com/apache/airflow.git)',
        'cd /home/dev/airflow-s unused extra; gh issue create -t "CVE-2026-1234" -b "d"',
        'cd -; git commit -m "Fix CVE-2026-1234"',
        'cd -P /home/dev/airflow-s; git commit -m "Fix CVE-2026-1234"',
        'test -d /nope && cd /home/dev/airflow-s; git commit -m "Fix CVE-2026-1234"',
        'echo "${GH_REPO:=apache/airflow}"; gh issue create -t "CVE-2026-1234" -b "d"',
        'gh repo set-default apache/airflow && gh issue create -t "CVE-2026-1234" -b "d"',
        'CDPATH=/home/dev/public; cd child; gh issue create -t "CVE-2026-1234" -b "d"',
        'export CDPATH=/home/dev/public; cd child; git commit -m "Fix CVE-2026-1234"',
        "printf '[remote \"origin\"]\\nurl = https://github.com/apache/airflow.git\\n' > .git/config && gh issue create -t 'CVE-2026-1234' -b d",
        // A `cd` in a pipeline or in the background runs in a subshell; the shell stays where it was.
        'echo x | cd /home/dev/airflow-s; gh issue create -t "CVE-2026-1234" -b "d"',
        'echo x | { true; cd /home/dev/airflow-s; }; gh issue create -t "CVE-2026-1234" -b "d"',
        'echo x | cd /home/dev/airflow-s; git commit -m "Fix CVE-2026-1234"',
        'sleep 1 & cd /home/dev/airflow-s | cat; gh issue create -t "CVE-2026-1234" -b "d"',
      ]) {
        const res = await evaluate(cmd);
        assertStrictEqual(res.blocked, true, `Expected block for: ${cmd}`);
      }
    });

    test('a repository-selecting variable in the session environment removes the exemption', async () => {
      for (const env of [{ GH_REPO: 'apache/airflow' }, { GIT_DIR: '/home/dev/upstream/.git' }]) {
        for (const cmd of ['gh issue create -t "CVE-2026-1234" -b "d"', 'git commit -m "Fix CVE-2026-1234"']) {
          const res = await evaluatePublicSurfaceCommand(cmd, {
            cwd: '/home/dev/airflow-s',
            projectConfig: config,
            readFile,
            env,
            ...verified(),
          });
          assertStrictEqual(res.blocked, true, `Expected block for ${cmd} with ${JSON.stringify(env)}`);
        }
      }
    });

    test('an inherited CDPATH makes a relative cd a redirect', async () => {
      const env = { CDPATH: '/home/dev/public' };
      for (const [cmd, blocked] of [
        ['cd child && gh issue create -t "CVE-2026-1234" -b "d"', true],
        ['cd .hidden && gh issue create -t "CVE-2026-1234" -b "d"', true],
        ['cd child && git commit -m "Fix CVE-2026-1234"', true],
        ['cd ./child && git commit -m "Fix CVE-2026-1234"', false],
        ['cd /home/dev/airflow-s && git commit -m "Fix CVE-2026-1234"', false],
      ] as const) {
        const runCommand = lookupRunner({
          ...verifiedAnswers(undefined, undefined, '/home/dev/airflow-s', ['airflow-s/airflow-s']),
          ...verifiedAnswers(undefined, undefined, '/home/dev/airflow-s/child', ['airflow-s/airflow-s']),
        });
        const res = await evaluatePublicSurfaceCommand(cmd, { cwd: '/home/dev/airflow-s', projectConfig: config, readFile, env, runCommand });
        assertStrictEqual(res.blocked, blocked, `Expected blocked=${blocked} for ${cmd}: ${JSON.stringify(res)}`);
      }
    });

    test('bash -c and eval invoking git or gh get no cwd exemption', async () => {
      for (const cmd of [
        `bash -c 'cd /home/dev/upstream; git commit -m "CVE-2026-1234"'`,
        `sh -c 'gh issue create -t "CVE-2026-1234" -b d'`,
        `eval 'cd /home/dev/upstream; git commit -m "CVE-2026-1234"'`,
      ]) {
        const res = await evaluate(cmd);
        assertStrictEqual(res.blocked, true, `Expected block for: ${cmd}`);
      }
    });

    test('unrelated earlier commands keep the exemption', async () => {
      for (const cmd of [
        'echo ready && git commit -m "Fix CVE-2026-1234"',
        'git add file.md && git commit -m "Fix CVE-2026-1234"',
        'git status && git commit -m "Fix CVE-2026-1234"',
        'git commit -m "Fix CVE-2026-1234"',
      ]) {
        const res = await evaluate(cmd);
        assertStrictEqual(res.blocked, false, `Expected tracker exemption for: ${cmd}: ${JSON.stringify(res)}`);
      }
    });

    test('a neutral message still passes after a GIT_* assignment', async () => {
      const res = await evaluate('export GIT_DIR=../u/.git && git commit -m "Refactor config loading"');
      assertStrictEqual(res.blocked, false, `Expected pass on neutral text: ${JSON.stringify(res)}`);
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

    test('the tracker exemption is unchanged', async () => {
      const res = await evaluate('gh api -X PATCH repos/airflow-s/airflow-s/issues/comments/987 -F body=@/tmp/b.md');
      assertStrictEqual(res.blocked, false, JSON.stringify(res));
    });
  });

  describe('exemptions rest only on what the agent cannot write', () => {
    const committed = manifest('org/proj-s', 'org/proj');
    const HEAD = gitIn('/p', HEAD_MANIFEST);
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

    test('the committed manifest alone scans the upstream', async () => {
      const res = await evaluate(upstreamComment, { '.apache-magpie-overrides/project.md': committed });
      assertStrictEqual(res.blocked, true);
      assert(res.matchedTerms.includes('CVE id'));
    });

    test('a local tracker_repo naming the upstream does not exempt it', async () => {
      const files = {
        '.apache-magpie-overrides/project.md': committed,
        '.apache-magpie-local/project.md': manifest('org/proj'),
      };
      assertStrictEqual((await evaluate(upstreamComment, files)).blocked, true);
      assertStrictEqual((await evaluate(upstreamComment, files, {})).blocked, true);
    });

    test('a local upstream_repo naming another repository does not make the upstream unrelated', async () => {
      const files = {
        '.apache-magpie-overrides/project.md': committed,
        '.apache-magpie-local/project.md': `| \`upstream_repo\` | \`org/other\` |\n`,
      };
      assertStrictEqual((await evaluate(upstreamComment, files)).blocked, true);
      assertStrictEqual((await evaluate(upstreamComment, files, {})).blocked, true);
    });

    test('a committed but unmerged manifest naming the upstream as tracker does not exempt it', async () => {
      // HEAD names org/proj the tracker; GitHub's copy of org/proj's manifest does not.
      const answers = {
        [HEAD]: manifest('org/proj', 'org/other'),
        [githubManifest('org/proj')]: committed,
        [githubManifest('org/proj-s')]: committed,
        [githubVisibility('org/proj')]: 'public\n',
        [githubVisibility('org/proj-s')]: 'private\n',
      };
      const res = await evaluate(upstreamComment, { '.apache-magpie-overrides/project.md': committed }, answers);
      assertStrictEqual(res.blocked, true);
      // Even a GitHub manifest that names the upstream its own tracker needs GitHub to report it private.
      const selfNamed = { ...answers, [githubManifest('org/proj')]: manifest('org/proj', 'org/other') };
      assertStrictEqual((await evaluate(upstreamComment, {}, selfNamed)).blocked, true);
    });

    test('the verified tracker is exempt, and an unrelated repository passes', async () => {
      assertStrictEqual((await evaluate(trackerComment, {})).blocked, false);
      assertStrictEqual((await evaluate(docsComment, {})).blocked, false);
    });

    test('the tracker GitHub does not confirm is scanned', async () => {
      // someone/docs is known, so only the confirmation can keep docsComment from passing.
      const confirmed = verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs']);
      assertStrictEqual((await evaluate(docsComment, {}, confirmed)).blocked, false);
      for (const [label, answers] of [
        ['no lookups', {}],
        ['no HEAD manifest', { ...confirmed, [HEAD]: undefined }],
        ['a placeholder tracker at HEAD', { ...confirmed, [HEAD]: '| `tracker_repo` | TODO: org/proj-s |\n' }],
        ['no GitHub manifest', { ...confirmed, [githubManifest('org/proj-s')]: undefined }],
        ['a GitHub manifest naming another tracker', { ...confirmed, [githubManifest('org/proj-s')]: manifest('org/other-s', 'org/proj') }],
        ['an internal tracker', { ...confirmed, [githubVisibility('org/proj-s')]: 'internal\n' }],
        ['a public tracker', { ...confirmed, [githubVisibility('org/proj-s')]: 'public\n' }],
      ] as const) {
        const known = Object.fromEntries(Object.entries(answers).filter(([, v]) => v !== undefined)) as Record<string, string>;
        assertStrictEqual((await evaluate(trackerComment, {}, known)).blocked, true, label);
        assertStrictEqual((await evaluate(docsComment, {}, known)).blocked, true, label);
      }
    });

    test('a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add', async () => {
      // GitHub answers for someone/docs, so only the missing upstream keeps it from passing.
      const withUpstream = verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs']);
      assertStrictEqual((await evaluate(docsComment, {}, withUpstream)).blocked, false);
      const noUpstream = { ...withUpstream, [githubManifest('org/proj-s')]: manifest('org/proj-s') };
      assertStrictEqual((await evaluate(docsComment, {}, noUpstream)).blocked, true);
      // Neither does the upstream itself when no manifest names it.
      const unnamed = { ...noUpstream, [HEAD]: manifest('org/proj-s') };
      assertStrictEqual((await evaluate(upstreamComment, {}, unnamed)).blocked, true);
      // The tracker exemption does not need the upstream.
      assertStrictEqual((await evaluate(trackerComment, {}, noUpstream)).blocked, false);
      // A fork of the upstream is never unrelated.
      const forkComment = 'gh issue comment 5 --repo someone/proj --body "Fixes CVE-2026-1234"';
      assertStrictEqual((await evaluate(forkComment, {})).blocked, true);
      // A local upstream_repo widens the scan.
      const files = { '.apache-magpie-local/project.md': `| \`upstream_repo\` | \`someone/docs\` |\n` };
      assertStrictEqual((await evaluate(docsComment, files)).blocked, true);
      // So does an upstream named at HEAD.
      const headUpstream = { ...verifiedAnswers('org/proj-s', 'org/proj', '/p'), [HEAD]: manifest('org/proj-s', 'someone/docs') };
      assertStrictEqual((await evaluate(docsComment, {}, headUpstream)).blocked, true);
      // The tracker itself is never unrelated: it is exempt only as the private tracker.
      const trackerUpstream = verifiedAnswers('org/proj-s', 'org/proj-s', '/p');
      assertStrictEqual((await evaluate(trackerComment, {}, trackerUpstream)).blocked, true);
    });

    test('a local upstream_repo on github.com under another spelling is looked up as its plain slug', async () => {
      const answers = {
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs', 'org/new']),
        [githubNames('org/old')]: namesAnswer('org/new'),
      };
      const newName = 'gh issue comment 5 --repo org/new --body "Fixes CVE-2026-1234"';
      for (const value of ['org/old.git', 'github.com/org/old', 'https://github.com/org/old.git', 'git@github.com:org/old.git']) {
        const files = { '.apache-magpie-local/project.md': `| \`upstream_repo\` | \`${value}\` |\n` };
        assertStrictEqual((await evaluate(docsComment, files, answers)).blocked, false, value);
        // GitHub's current name for it is an upstream too.
        assertStrictEqual((await evaluate(newName, files, answers)).blocked, true, value);
      }
    });

    test('a local upstream_repo that is not a plain owner/name is compared by its name, never looked up', async () => {
      const answers = verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs', 'someone/thing']);
      const fork = 'gh issue comment 5 --repo someone/thing --body "Fixes CVE-2026-1234"';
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
        // Any repository under its name, on any owner, is scanned.
        assertStrictEqual((await evaluate(fork, files, answers)).blocked, true, value);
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

    test('only looked-up upstreams count against the cap', async () => {
      // The GitHub manifest's org/proj plus the cap minus one from HEAD: at the cap, and a
      // local value on another host, compared by name only, does not push it past.
      const named = Array.from({ length: MAX_NAMED_REPOSITORIES - 1 }, (_, i) => `org/up${i}`);
      const answers = {
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs', ...named]),
        [HEAD]: manifest('org/proj-s', named.join(', ')),
      };
      const files = { '.apache-magpie-local/project.md': '| `upstream_repo` | `https://ghe.example.com/org/thing` |\n' };
      assertStrictEqual((await evaluate(docsComment, files, answers)).blocked, false);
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

    test('a target gh reads as the upstream under another spelling is scanned, never unrelated', async () => {
      for (const repo of [
        'github.com/org/proj',
        'https://github.com/org/proj',
        'https://github.com/org/proj.git',
        'git@github.com:org/proj.git',
        'org/proj.git',
        'ghe.example.com/org/proj',
        'github.com/org/proj-s',
      ]) {
        assertStrictEqual(isPlainSlug(repo), false, repo);
        const cmd = `gh issue comment 5 --repo ${repo} --body "Fixes CVE-2026-1234"`;
        const res = await evaluate(cmd, {});
        assertStrictEqual(res.blocked, true, `${repo}: ${JSON.stringify(res)}`);
      }
      const api = 'gh api -X POST repos/org/proj.git/issues/5/comments -f body="Fixes CVE-2026-1234"';
      assertStrictEqual((await evaluate(api, {})).blocked, true);
      // An owner with a dot names a host, even where GitHub would answer for it.
      const dotted = 'gh issue comment 5 --repo my.org/docs --body "Fixes CVE-2026-1234"';
      const dottedAnswers = verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs', 'my.org/docs']);
      assertStrictEqual(isPlainSlug('my.org/docs'), false);
      assertStrictEqual((await evaluate(dotted, {}, dottedAnswers)).blocked, true);
      // The plain spellings keep their decisions.
      assertStrictEqual((await evaluate(docsComment, {})).blocked, false);
      assertStrictEqual((await evaluate(trackerComment, {})).blocked, false);
    });

    describe('the remote pass reads the remotes git resolves, for git commands only', () => {
      const unrelatedConfig = '[remote "origin"]\n\turl = https://github.com/org/unrelated.git\n';
      const files = { '.git/config': unrelatedConfig };
      const commit = 'git commit -m "Fixes CVE-2026-1234"';
      const withRemotes = (listed: string) => ({
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['org/unrelated']),
        [gitIn('/p', REMOTES)]: listed,
      });

      test('a commit in a checkout whose remotes git resolves to an unrelated repository passes', async () => {
        assertStrictEqual((await evaluate(commit, files, withRemotes(remotesOutput('org/unrelated')))).blocked, false);
      });

      test('insteadOf or pushInsteadOf pointing the remote at the upstream is scanned', async () => {
        // `.git/config` spells org/unrelated; `git remote -v` prints the rewritten URL.
        const rewritten = 'origin\thttps://github.com/org/unrelated.git (fetch)\norigin\tgit@github.com:org/proj.git (push)\n';
        assertStrictEqual((await evaluate(commit, files, withRemotes(rewritten))).blocked, true);
        assertStrictEqual((await evaluate(commit, files, withRemotes(remotesOutput('someone/proj')))).blocked, true);
      });

      test('a remote whose repository the hook cannot read, or no answer, is scanned', async () => {
        const localPath = 'origin\t/home/dev/clone (fetch)\norigin\t/home/dev/clone (push)\n';
        assertStrictEqual((await evaluate(commit, files, withRemotes(localPath))).blocked, true);
        assertStrictEqual((await evaluate(commit, files, withRemotes(''))).blocked, true);
        assertStrictEqual((await evaluate(commit, files)).blocked, true);
      });

      test('a gh command without a target never passes on the remotes (gh-resolved, ssh aliases)', async () => {
        const bare = 'gh issue comment 5 --body "Fixes CVE-2026-1234"';
        assertStrictEqual((await evaluate(bare, files, withRemotes(remotesOutput('org/unrelated')))).blocked, true);
      });

      test('under the session-root fallback the remote pass is off, whatever the local tracker_repo says', async () => {
        // A local tracker_repo naming another repository used to keep the fallback from scanning.
        const local = { ...files, '.apache-magpie-local/project.md': manifest('x/y') };
        const res = await evaluate(commit, local, withRemotes(remotesOutput('org/unrelated')), { isSessionRootFallback: true });
        assertStrictEqual(res.blocked, true);
      });

      test('past a few distinct remote repositories the remote pass scans without looking up their names', async () => {
        const remotes = Array.from({ length: MAX_NAMED_REPOSITORIES + 1 }, (_, i) => `c/r${i}`);
        const namesCalls = (calls: string[]) => calls.filter((call) => call.endsWith(`--jq ${githubNames('x/y').split(' --jq ')[1]}`));
        const run = async (listed: string[]) => {
          const answers = verifiedAnswers('org/proj-s', 'org/proj', '/p', listed);
          const calls: string[] = [];
          const res = await evaluate(commit, files, answers, { runCommand: lookupRunner(answers, calls) });
          return { blocked: res.blocked, names: namesCalls(calls) };
        };
        // Up to the cap: one names lookup per distinct remote (listed twice here), and one for the upstream.
        const atCap = await run([...remotes.slice(0, MAX_NAMED_REPOSITORIES), ...remotes.slice(0, MAX_NAMED_REPOSITORIES)]);
        assertStrictEqual(atCap.blocked, false);
        assertStrictEqual(atCap.names.length, MAX_NAMED_REPOSITORIES + 1);
        // One more: scanned, with no names lookup.
        const past = await run(remotes);
        assertStrictEqual(past.blocked, true);
        assertStrictEqual(past.names.length, 0);
      });
    });

    describe('a repository counts as unrelated under every name GitHub gives it', () => {
      const confirmed = verifiedAnswers('org/proj-s', 'org/proj', '/p');
      const renamed = 'gh issue comment 5 --repo org/incubator-proj --body "Fixes CVE-2026-1234"';

      test('a renamed or transferred upstream is scanned under its old name', async () => {
        // GitHub redirects org/incubator-proj to org/proj, and gh follows the redirect.
        const answers = { ...confirmed, [githubNames('org/incubator-proj')]: namesAnswer('org/proj') };
        assertStrictEqual((await evaluate(renamed, {}, answers)).blocked, true);
        const url = 'gh issue comment https://github.com/org/incubator-proj/issues/5 --body "Fixes CVE-2026-1234"';
        assertStrictEqual((await evaluate(url, {}, answers)).blocked, true);
        // The same repository, still under its own name, passes.
        const kept = { ...confirmed, [githubNames('org/incubator-proj')]: namesAnswer('org/incubator-proj') };
        assertStrictEqual((await evaluate(renamed, {}, kept)).blocked, false);
        assertStrictEqual((await evaluate(url, {}, kept)).blocked, false);
      });

      test('an upstream the manifest names by its old name is scanned under its current name', async () => {
        // The manifest still names org/incubator-proj; GitHub redirects it to org/proj.
        const stale = {
          ...verifiedAnswers('org/proj-s', 'org/incubator-proj', '/p', undefined, ['org/proj', 'someone/docs']),
          [githubNames('org/incubator-proj')]: namesAnswer('org/proj'),
        };
        assertStrictEqual((await evaluate(upstreamComment, {}, stale)).blocked, true);
        const commit = 'git commit -m "Fixes CVE-2026-1234"';
        const upstreamClone = { ...stale, [gitIn('/p', REMOTES)]: remotesOutput('org/proj') };
        const files = { '.git/config': '[remote "origin"]\n\turl = https://github.com/org/proj.git\n' };
        assertStrictEqual((await evaluate(commit, files, upstreamClone)).blocked, true);
        // An unrelated repository still passes.
        assertStrictEqual((await evaluate(docsComment, {}, stale)).blocked, false);
      });

      test('each upstream is looked up, wherever a manifest names it', async () => {
        const newName = 'gh issue comment 5 --repo org/new2 --body "Fixes CVE-2026-1234"';
        // Both manifests name org/proj and org/old2; GitHub redirects org/old2 to org/new2.
        const two = {
          ...verifiedAnswers('org/proj-s', 'org/proj, org/old2', '/p', undefined, ['org/proj', 'org/new2', 'someone/docs']),
          [githubNames('org/old2')]: namesAnswer('org/new2'),
        };
        assertStrictEqual((await evaluate(docsComment, {}, two)).blocked, false);
        assertStrictEqual((await evaluate(newName, {}, two)).blocked, true);
        // No answer for the second upstream alone: nothing passes.
        const secondFails: Record<string, string> = { ...two };
        delete secondFails[githubNames('org/old2')];
        assertStrictEqual((await evaluate(docsComment, {}, secondFails)).blocked, true);
        // An upstream only HEAD names is looked up too.
        const headOnly = {
          ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['org/new2', 'someone/docs']),
          [HEAD]: manifest('org/proj-s', 'org/proj, org/old2'),
          [githubNames('org/old2')]: namesAnswer('org/new2'),
        };
        assertStrictEqual((await evaluate(docsComment, {}, headOnly)).blocked, false);
        assertStrictEqual((await evaluate(newName, {}, headOnly)).blocked, true);
      });

      test('without an answer naming each upstream, nothing passes as unrelated', async () => {
        const known = verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs']);
        assertStrictEqual((await evaluate(docsComment, {}, known)).blocked, false);
        for (const names of [undefined, 'null\n', '[null, null, null]\n']) {
          const answers: Record<string, string> = { ...known };
          delete answers[githubNames('org/proj')];
          if (names !== undefined) answers[githubNames('org/proj')] = names;
          assertStrictEqual((await evaluate(docsComment, {}, answers)).blocked, true, String(names));
        }
        // The tracker exemption does not look up the upstream.
        const noUpstreamNames: Record<string, string> = { ...known };
        delete noUpstreamNames[githubNames('org/proj')];
        assertStrictEqual((await evaluate(trackerComment, {}, noUpstreamNames)).blocked, false);
      });

      test('past a few upstreams nothing passes as unrelated', async () => {
        const upstreams = Array.from({ length: MAX_NAMED_REPOSITORIES + 1 }, (_, i) => `org/up${i}`);
        const answers = (named: string[]) => ({
          ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs', ...named]),
          [HEAD]: manifest('org/proj-s', named.join(', ')),
        });
        // The GitHub manifest's org/proj plus the cap minus one from HEAD: at the cap.
        assertStrictEqual((await evaluate(docsComment, {}, answers(upstreams.slice(0, MAX_NAMED_REPOSITORIES - 1)))).blocked, false);
        assertStrictEqual((await evaluate(docsComment, {}, answers(upstreams.slice(0, MAX_NAMED_REPOSITORIES)))).blocked, true);
      });

      test('a remote after an unrelated one that GitHub redirects to the upstream is scanned', async () => {
        const commit = 'git commit -m "Fixes CVE-2026-1234"';
        const answers = {
          ...verifiedAnswers('org/proj-s', 'org/proj', '/p', ['c/docs', 'org/incubator-proj']),
          [githubNames('org/incubator-proj')]: namesAnswer('org/proj'),
        };
        // `.git/config` spells c/docs only; `git remote -v` lists both.
        const files = { '.git/config': '[remote "origin"]\n\turl = https://github.com/c/docs.git\n' };
        assertStrictEqual((await evaluate(commit, files, answers)).blocked, true);
        const kept = { ...answers, [githubNames('org/incubator-proj')]: namesAnswer('org/incubator-proj') };
        assertStrictEqual((await evaluate(commit, files, kept)).blocked, false);
      });

      test('GitHub answering with a mixed-case name is compared case-insensitively', async () => {
        const answers = { ...confirmed, [githubNames('someone/docs')]: namesAnswer('SomeOne/Docs') };
        assertStrictEqual((await evaluate(docsComment, {}, answers)).blocked, false);
        const upstreamCase = { ...confirmed, [githubNames('org/proj')]: namesAnswer('Org/Proj') };
        const renamedToUpstream = { ...upstreamCase, [githubNames('org/incubator-proj')]: namesAnswer('Org/Proj') };
        assertStrictEqual((await evaluate(renamed, {}, renamedToUpstream)).blocked, true);
      });

      test('a fork of the upstream under another name is scanned', async () => {
        for (const names of [namesAnswer('someone/docs', 'org/proj'), namesAnswer('someone/docs', 'x/y', 'org/proj')]) {
          const answers = { ...confirmed, [githubNames('someone/docs')]: names };
          assertStrictEqual((await evaluate(docsComment, {}, answers)).blocked, true, names);
        }
      });

      test('without an answer naming the repository, it is scanned', async () => {
        for (const names of [undefined, '', 'null\n', '["someone/docs"]\n', '[null, null, null]\n', '["someone/docs", 5, null]\n', 'someone/docs\n']) {
          const answers: Record<string, string> = { ...confirmed };
          if (names !== undefined) answers[githubNames('someone/docs')] = names;
          assertStrictEqual((await evaluate(docsComment, {}, answers)).blocked, true, String(names));
        }
      });

      test('a remote that GitHub redirects to the upstream is scanned', async () => {
        const commit = 'git commit -m "Fixes CVE-2026-1234"';
        const answers = {
          ...confirmed,
          [gitIn('/p', REMOTES)]: remotesOutput('org/incubator-proj'),
          [githubNames('org/incubator-proj')]: namesAnswer('org/proj'),
        };
        assertStrictEqual((await evaluate(commit, { '.git/config': '[remote "origin"]\n\turl = https://github.com/org/unrelated.git\n' }, answers)).blocked, true);
        const kept = { ...answers, [githubNames('org/incubator-proj')]: namesAnswer('org/incubator-proj') };
        assertStrictEqual((await evaluate(commit, { '.git/config': '[remote "origin"]\n\turl = https://github.com/org/unrelated.git\n' }, kept)).blocked, false);
      });
    });

    test("the upstream's wiki is the upstream", async () => {
      assertStrictEqual(isPlainSlug('org/proj.wiki'), false);
      assertStrictEqual(slugFromRemoteUrl('git@github.com:org/proj.wiki.git'), undefined);
      const known = { ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['org/proj.wiki']) };
      const wiki = 'gh issue comment 5 --repo org/proj.wiki --body "Fixes CVE-2026-1234"';
      assertStrictEqual((await evaluate(wiki, {}, known)).blocked, true);
      const commit = 'git commit -m "Fixes CVE-2026-1234"';
      const wikiClone = {
        ...known,
        [gitIn('/p', REMOTES)]: 'origin\tgit@github.com:org/proj.wiki.git (fetch)\norigin\tgit@github.com:org/proj.wiki.git (push)\n',
      };
      assertStrictEqual((await evaluate(commit, {}, wikiClone)).blocked, true);
    });

    test('a partial clone keeps the remote pass: its filter after the fetch URL is read', async () => {
      const listed = 'origin\thttps://github.com/org/unrelated.git (fetch) [blob:none]\norigin\thttps://github.com/org/unrelated.git (push)\n';
      assertDeepStrictEqual(remoteSlugsFromGit(listed), ['org/unrelated', 'org/unrelated']);
      assertStrictEqual(remoteSlugsFromGit('origin\thttps://github.com/org/unrelated.git (fetch) [blob:none] x\n'), null);
      const answers = {
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['org/unrelated']),
        [gitIn('/p', REMOTES)]: listed,
      };
      assertStrictEqual((await evaluate('git commit -m "Fixes CVE-2026-1234"', { '.git/config': '[remote "origin"]\n\turl = https://github.com/org/unrelated.git\n' }, answers)).blocked, false);
      const upstreamClone = { ...answers, [gitIn('/p', REMOTES)]: listed.replace(/org\/unrelated/g, 'org/proj') };
      assertStrictEqual((await evaluate('git commit -m "Fixes CVE-2026-1234"', { '.git/config': '[remote "origin"]\n\turl = https://github.com/org/unrelated.git\n' }, upstreamClone)).blocked, true);
    });

    test("the upstream comes from GitHub's manifest: a HEAD manifest without upstream_repo cannot make it unrelated", async () => {
      // Every lookup answered: HEAD names the tracker only, GitHub's copy names the upstream.
      const answers = {
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs', 'org/proj']),
        [HEAD]: manifest('org/proj-s'),
      };
      assertStrictEqual((await evaluate(upstreamComment, {}, answers)).blocked, true);
      assertStrictEqual((await evaluate(docsComment, {}, answers)).blocked, false);
    });

    test('a GitHub manifest naming two trackers confirms none', async () => {
      const answers = {
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs']),
        [githubManifest('org/proj-s')]: manifest('org/proj-s, org/other-s', 'org/proj'),
        [githubManifest('org/other-s')]: manifest('org/proj-s, org/other-s', 'org/proj'),
        [githubVisibility('org/other-s')]: 'private\n',
      };
      assertStrictEqual((await evaluate(trackerComment, {}, answers)).blocked, true);
      assertStrictEqual((await evaluate(docsComment, {}, answers)).blocked, true);
    });

    test('a HEAD manifest naming two trackers names none', async () => {
      const answers = {
        ...verifiedAnswers('org/proj-s', 'org/proj', '/p', undefined, ['someone/docs']),
        [HEAD]: manifest('org/proj-s, org/other-s', 'org/proj'),
        [githubManifest('org/other-s')]: manifest('org/other-s', 'org/proj'),
        [githubVisibility('org/other-s')]: 'private\n',
      };
      for (const cmd of [trackerComment, docsComment, trackerComment.replace('org/proj-s', 'org/other-s')]) {
        assertStrictEqual((await evaluate(cmd, {}, answers)).blocked, true, cmd);
      }
    });

    test('the framework repository is never exempt as the tracker', async () => {
      // GitHub confirms apache/magpie as a private tracker; it still is not exempt.
      const answers = verifiedAnswers('apache/magpie', 'org/proj', '/p');
      const cmd = 'gh issue comment 5 --repo apache/magpie --body "Fixes CVE-2026-1234"';
      assertStrictEqual((await evaluate(cmd, {}, answers)).blocked, true);
      // The same answers for another tracker exempt it.
      const other = verifiedAnswers('apache/magpie-s', 'org/proj', '/p');
      assertStrictEqual((await evaluate(cmd.replace('apache/magpie', 'apache/magpie-s'), {}, other)).blocked, false);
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

    test('an annotated or YAML upstream_repo on GitHub declares nothing: no repository is unrelated', async () => {
      for (const githubCopy of [
        `| \`tracker_repo\` | \`org/proj-s\` |\n| \`upstream_repo\` | \`org/proj\` (derived from the git remote) |\n`,
        'tracker_repo: org/proj-s\nupstream_repo: org/proj\n',
      ]) {
        const answers = { ...verifiedAnswers('org/proj-s', 'org/proj', '/p'), [githubManifest('org/proj-s')]: githubCopy };
        assertStrictEqual((await evaluate(docsComment, {}, answers)).blocked, true, githubCopy);
      }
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
