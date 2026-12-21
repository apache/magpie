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
import { evaluateIssueCreateCommand, register, scanIssueText, shellWords } from './report-issue-guard.js';

function assert(condition: any, message?: string): void {
  if (!condition) throw new Error(message || 'Assertion failed');
}

function assertStrictEqual(actual: any, expected: any, message?: string): void {
  if (actual !== expected) {
    throw new Error(
      message || `Expected ${JSON.stringify(expected)} but got ${JSON.stringify(actual)}`
    );
  }
}

const CLEAN = 'The setup skill writes the wrong path on macOS. Version 0.9.0.';

describe('report-issue-guard mod (family:utilities)', () => {
  describe('scanIssueText', () => {
    test('passes clean text', () => {
      assertStrictEqual(scanIssueText(CLEAN).length, 0);
      assertStrictEqual(scanIssueText('').length, 0);
      assertStrictEqual(scanIssueText(null).length, 0);
    });

    test('reports each Step 2 category without echoing the secret', () => {
      const cve = scanIssueText('Fixes CVE-2026-12345 before the advisory.');
      assertStrictEqual(cve[0]?.category, 'cve-id');

      const token = scanIssueText('Use ghp_abcdefghijklmnopqrstuvwxyz0123456789 to reproduce.');
      assertStrictEqual(token[0]?.category, 'secret');
      assert(!JSON.stringify(token).includes('ghp_'));

      const endpoint = scanIssueText('The server at http://192.168.1.10:8080 fails.');
      assertStrictEqual(endpoint[0]?.category, 'private-endpoint');

      const home = scanIssueText('Logs are under /Users/alice/project/logs.');
      assertStrictEqual(home[0]?.category, 'local-path');

      const windows = scanIssueText('C:\\Users\\alice\\project\\logs');
      assertStrictEqual(windows[0]?.category, 'local-path');
    });
  });

  describe('shellWords', () => {
    test('joins adjacent quoted and unquoted pieces into one word', () => {
      assertStrictEqual(JSON.stringify(shellWords(`a "b c"'d'e f`)), JSON.stringify(['a', 'b cde', 'f']));
    });

    test('applies double-quote backslash rules and keeps other backslashes', () => {
      assertStrictEqual(shellWords('"x \\" \\$ \\\\ \\n"')[0], 'x " $ \\ \\n');
    });

    test("decodes $'...' escapes", () => {
      assertStrictEqual(shellWords("$'a\\x41\\101\\u0042\\n\\''")[0], "aAAB\n'");
    });

    test('splits on control operators', () => {
      assertStrictEqual(JSON.stringify(shellWords('a;b && c')), JSON.stringify(['a', ';', 'b', '&', '&', 'c']));
    });
  });

  describe('evaluateIssueCreateCommand', () => {
    const readNothing = async () => null;

    test('blocks a value the shell joins from adjacent quoted pieces', async () => {
      const result = await evaluateIssueCreateCommand(
        `gh issue create --title "bug" --body "see "'CVE-2026-12345'`,
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, true);
      const unquoted = await evaluateIssueCreateCommand(
        'gh issue create --title bug --body see\\ CVE-2026-12345',
        readNothing,
        '/repo'
      );
      assertStrictEqual(unquoted.blocked, true);
    });

    test("blocks a value hidden in a $'...' escape", async () => {
      const result = await evaluateIssueCreateCommand(
        "gh issue create --title bug --body $'\\x43VE-2026-12345'",
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, true);
      assert((result.reason || '').includes('a CVE id'));
    });

    test('scans every repeated option, not only the first', async () => {
      const result = await evaluateIssueCreateCommand(
        'gh issue create --title "bug" --body "clean" --body "CVE-2026-12345"',
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, true);
      const files = await evaluateIssueCreateCommand(
        'gh issue create -F clean.md -F notes/body.md',
        async (path: string) => (path === '/repo/notes/body.md' ? 'see CVE-2026-12345' : 'clean'),
        '/repo'
      );
      assertStrictEqual(files.blocked, true);
    });

    test('reads the --name=value, -xvalue and -x=value spellings', async () => {
      for (const command of [
        'gh issue create --title=bug --body="CVE-2026-12345"',
        'gh issue create -t bug -bCVE-2026-12345',
        'gh issue create -t bug -b=CVE-2026-12345',
        'gh issue create -tCVE-2026-12345',
      ]) {
        const result = await evaluateIssueCreateCommand(command, readNothing, '/repo');
        assertStrictEqual(result.blocked, true, `expected a block for: ${command}`);
      }
    });

    test('passes a clean value built from several pieces', async () => {
      const result = await evaluateIssueCreateCommand(
        `gh issue create --title "bug" --body "The setup skill "'writes the wrong path'`,
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, false);
    });

    test('blocks an inline body with a CVE id', async () => {
      const result = await evaluateIssueCreateCommand(
        'gh issue create --repo apache/magpie --title "bug" --body "CVE-2026-12345"',
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, true);
      assert((result.reason || '').startsWith('magpie-utilities: '));
      assert((result.reason || '').includes('a CVE id'));
    });

    test('blocks sensitive text after an escaped quote in a double-quoted body', async () => {
      const result = await evaluateIssueCreateCommand(
        'gh issue create --title "bug" --body "escaped \\" quote then CVE-2026-12345"',
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, true);
      assert((result.reason || '').includes('a CVE id'));
    });

    test('passes a clean body', async () => {
      const result = await evaluateIssueCreateCommand(
        `gh issue create --repo apache/magpie --title "bug" --body "${CLEAN}"`,
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, false);
    });

    test('reads and scans a --body-file', async () => {
      const result = await evaluateIssueCreateCommand(
        'gh issue create --repo apache/magpie --body-file notes/body.md --web',
        async (path: string) => (path === '/repo/notes/body.md' ? 'token ghp_abcdefghijklmnopqrstuvwxyz0123456789' : null),
        '/repo'
      );
      assertStrictEqual(result.blocked, true);
      assert((result.reason || '').includes('a GitHub token'));
    });

    test('reads the short flags -t, -b and -F', async () => {
      const title = await evaluateIssueCreateCommand('gh issue create -t "CVE-2026-12345"', readNothing, '/repo');
      assertStrictEqual(title.blocked, true);
      const body = await evaluateIssueCreateCommand('gh issue create -t "bug" -b "CVE-2026-12345"', readNothing, '/repo');
      assertStrictEqual(body.blocked, true);
      const file = await evaluateIssueCreateCommand(
        'gh issue create -t "bug" -F notes/body.md',
        async (path: string) => (path === '/repo/notes/body.md' ? 'see CVE-2026-12345' : null),
        '/repo'
      );
      assertStrictEqual(file.blocked, true);
    });

    test('ignores commands that are not gh issue create', async () => {
      const result = await evaluateIssueCreateCommand('gh pr create --title "CVE-2026-12345"', readNothing, '/repo');
      assertStrictEqual(result.blocked, false);
    });

    test('honours the explicit override', async () => {
      const result = await evaluateIssueCreateCommand(
        'MAGPIE_ALLOW_PUBLIC_SCRUB=1 gh issue create --title "CVE-2026-12345"',
        readNothing,
        '/repo'
      );
      assertStrictEqual(result.blocked, false);
    });

    test('fails open when the body file cannot be read', async () => {
      const result = await evaluateIssueCreateCommand(
        'gh issue create --body-file missing.md',
        async () => {
          throw new Error('not found');
        },
        '/repo'
      );
      assertStrictEqual(result.blocked, false);
    });
  });

  describe('register', () => {
    test('denies a matching command and calls next otherwise', async () => {
      let registeredHandler: any;
      const fakeOn = (event: string, filterOrHandler: any, maybeHandler?: any) => {
        if (event === 'tool.call') registeredHandler = maybeHandler || filterOrHandler;
      };
      register(fakeOn);
      assert(typeof registeredHandler === 'function');

      const fakeSession = {
        session: { root: async () => '/repo', cwd: async () => '/repo/subdir' },
        fs: { read: async () => null },
      };

      let nextCalled = false;
      const fakeNext = () => {
        nextCalled = true;
        return { ok: true };
      };

      const denied = await registeredHandler(
        fakeSession,
        { command: 'gh issue create --title "CVE-2026-12345"' },
        fakeNext
      );
      assert((denied?.deny || '').includes('a CVE id'), 'the engine reads { deny: string }');
      assertStrictEqual(denied?.decision, undefined);
      assertStrictEqual(nextCalled, false);

      const allowed = await registeredHandler(
        fakeSession,
        { command: 'gh issue create --title "a clean bug"' },
        fakeNext
      );
      assertStrictEqual(allowed?.ok, true);
      assertStrictEqual(nextCalled, true);
    });

    test('resolves a relative --body-file from the working directory', async () => {
      let registeredHandler: any;
      register((event: string, filterOrHandler: any, maybeHandler?: any) => {
        if (event === 'tool.call') registeredHandler = maybeHandler || filterOrHandler;
      });
      const paths: string[] = [];
      const session = {
        session: { root: async () => '/repo', cwd: async () => '/repo/subdir' },
        fs: {
          read: async (path: string) => {
            paths.push(path);
            return null;
          },
        },
      };
      await registeredHandler(session, { command: 'gh issue create --body-file draft.md' }, () => ({ ok: true }));
      assertStrictEqual(paths[0], '/repo/subdir/draft.md');
    });
  });
});
