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
import { isSigningGitCommand } from './signing-wait-toast.js';

function assertStrictEqual(actual: unknown, expected: unknown): void {
  if (actual !== expected) {
    throw new Error(`Expected ${String(expected)}, got ${String(actual)}`);
  }
}

describe('isSigningGitCommand', () => {
  test('detects explicit git commit and git tag signing flags', () => {
    assertStrictEqual(isSigningGitCommand('git commit -S -m "test"'), true);
    assertStrictEqual(isSigningGitCommand('git commit --gpg-sign -m "test"'), true);
    assertStrictEqual(isSigningGitCommand('git tag -s v1.0.0 -m "release"'), true);
    assertStrictEqual(isSigningGitCommand('git tag --sign v1.0.0'), true);
  });

  test('ignores non-signing, dry-run, and help commands', () => {
    assertStrictEqual(isSigningGitCommand('git status'), false);
    assertStrictEqual(isSigningGitCommand('git commit -m "test"'), false);
    assertStrictEqual(isSigningGitCommand('git commit -S --dry-run -m "test"'), false);
    assertStrictEqual(isSigningGitCommand('git tag -s --help'), false);
    assertStrictEqual(isSigningGitCommand('echo "git commit -S"'), false);
  });
});
