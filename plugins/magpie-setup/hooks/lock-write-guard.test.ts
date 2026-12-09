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
import { evaluateLockWrite } from './lock-write-guard.js';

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

describe('lock-write-guard mod (family:setup)', () => {
  test('refuses the committed lock by name on POSIX and Windows paths', () => {
    for (const path of [
      '/repo/.apache-magpie.lock',
      'C:\\repo\\.apache-magpie.lock',
      '.apache-magpie.lock',
    ]) {
      const result = evaluateLockWrite(path);
      assertStrictEqual(result.blocked, true, path);
      assert((result.reason || '').includes('agent-guard[lock-write]'));
    }
  });

  test('leaves the per-machine lock and every other file alone', () => {
    for (const path of [
      '/repo/.apache-magpie.local.lock',
      '/repo/.apache-magpie.lock.bak',
      '/repo/notes.md',
      '/repo/.apache-magpie.lock/reports/x.md',
    ]) {
      assertStrictEqual(evaluateLockWrite(path).blocked, false, path);
    }
    assertStrictEqual(evaluateLockWrite(null).blocked, false);
    assertStrictEqual(evaluateLockWrite('').blocked, false);
  });
});
