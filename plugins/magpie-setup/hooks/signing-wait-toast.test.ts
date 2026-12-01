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

import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import register, { SIGNING_WAIT_TOAST, isSigningGitCommand } from './signing-wait-toast.ts';

describe('isSigningGitCommand', () => {
  test('detects explicit git commit and git tag signing flags', () => {
    assert.equal(isSigningGitCommand('git commit -S -m "test"'), true);
    assert.equal(isSigningGitCommand('git commit --gpg-sign -m "test"'), true);
    assert.equal(isSigningGitCommand('git tag -s v1.0.0 -m "release"'), true);
    assert.equal(isSigningGitCommand('git tag --sign v1.0.0'), true);
  });

  test('ignores non-signing, dry-run, and help commands', () => {
    assert.equal(isSigningGitCommand('git status'), false);
    assert.equal(isSigningGitCommand('git commit -m "test"'), false);
    assert.equal(isSigningGitCommand('git commit -S --dry-run -m "test"'), false);
    assert.equal(isSigningGitCommand('git tag -s --help'), false);
    assert.equal(isSigningGitCommand('echo "git commit -S"'), false);
  });
});

describe('signing-wait-toast mod', () => {
  test('emits toast on signing Bash command and calls next(e)', async () => {
    const toasts: unknown[] = [];
    let handler: ((e: any, next: (ev: any) => Promise<any>) => Promise<any>) | undefined;
    (globalThis as any).$ = { ui: { toast: (t: unknown) => toasts.push(t) } };
    register((event: string, fn: any) => {
      if (event === 'tool.call') handler = fn;
    });
    assert.ok(handler);

    let nextCalled = false;
    await handler(
      { tool: 'Bash', input: { command: 'git commit -S -m "feat: x"' } },
      async () => {
        nextCalled = true;
        return 'ok';
      },
    );
    delete (globalThis as any).$;
    assert.equal(nextCalled, true);
    assert.equal(toasts.length, 1);
    assert.deepEqual(toasts[0], { message: SIGNING_WAIT_TOAST, kind: 'info' });
  });

  test('fails open when $.ui.toast is absent', async () => {
    let handler: ((e: any, next: (ev: any) => Promise<any>) => Promise<any>) | undefined;
    delete (globalThis as any).$;
    register((event: string, fn: any) => {
      if (event === 'tool.call') handler = fn;
    });
    assert.ok(handler);

    const res = await handler(
      { tool: 'Bash', input: { command: 'git tag -s v1.0.0' } },
      async () => 'ok',
    );
    assert.equal(res, 'ok');
  });
});
