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
  checkCommitTrailers,
  checkSpdxHeaders,
  checkUnresolvedPlaceholders,
  formatPreFirstPrChecklist,
  handlePreFirstPrCheckCommand,
} from './pre-first-pr-check-command.js';

function assertEqual<T>(actual: T, expected: T, msg?: string): void {
  if (actual !== expected) {
    throw new Error(`${msg ?? 'assertEqual'}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

function assertOk(cond: unknown, msg?: string): asserts cond {
  if (!cond) {
    throw new Error(msg ?? 'assertOk failed');
  }
}

describe('pre-first-pr-check-command', () => {
  test('checkSpdxHeaders flags missing SPDX-License-Identifier', () => {
    const pass = checkSpdxHeaders([
      { path: 'a.ts', content: '// SPDX-License-Identifier: Apache-2.0\n' },
    ]);
    assertEqual(pass.status, 'PASS');

    const fail = checkSpdxHeaders([{ path: 'b.ts', content: 'export const x = 1;\n' }]);
    assertEqual(fail.status, 'FAIL');
    assertOk(fail.detail.includes('b.ts'));
  });

  test('checkCommitTrailers rejects AI Co-Authored-By and passes Generated-by', () => {
    const bad = checkCommitTrailers(['feat: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>']);
    assertEqual(bad.status, 'FAIL');

    const good = checkCommitTrailers(['feat: x\n\nGenerated-by: Antigravity']);
    assertEqual(good.status, 'PASS');
  });

  test('all checklist comparisons use the upstream of main or fall back to origin/main', async () => {
    for (const upstream of ['a'.repeat(40), '', null]) {
      const ranges: string[] = [];
      await handlePreFirstPrCheckCommand(
        async (args) => {
          if (args[0] === 'rev-parse') {
            assertOk(args.includes('main@{upstream}'));
            if (upstream === null) throw new Error('git rev-parse exited with status 1');
            return upstream + '\n';
          }
          ranges.push(args[args.length - 1] ?? '');
          return '';
        },
        async () => ''
      );
      const base = upstream || 'origin/main';
      assertEqual(ranges.join(' '), `${base}...HEAD ${base}..HEAD ${base}...HEAD`);
    }
  });

  test('checkUnresolvedPlaceholders and handlePreFirstPrCheckCommand format checklist', async () => {
    const warn = checkUnresolvedPlaceholders(['+<upstream>']);
    assertEqual(warn.status, 'WARN');

    const res = await handlePreFirstPrCheckCommand(
      async (args) => {
        if (args[0] === 'rev-parse') return '';
        if (args[0] === 'diff' && args.includes('--name-only')) return 'new.ts\n';
        if (args[0] === 'log') return 'feat: add\n\nGenerated-by: Antigravity---MAGPIE-COMMIT-SEP---';
        return '+// SPDX-License-Identifier: Apache-2.0\n';
      },
      async () => '// SPDX-License-Identifier: Apache-2.0\n'
    );
    assertOk(res.text.includes('**[PASS]** SPDX headers on new files'));
    assertOk(res.text.includes('**[PASS]** Commit trailers'));
    assertOk(res.text.includes('**[PASS]** Placeholder convention'));

    const formatted = formatPreFirstPrChecklist([warn]);
    assertOk(formatted.includes('**[WARN]** Placeholder convention'));
  });
});
