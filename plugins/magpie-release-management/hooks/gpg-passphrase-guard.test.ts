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
import { evaluateGpgCommand } from './gpg-passphrase-guard.js';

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

describe('gpg-passphrase-guard mod (family:release-management)', () => {
  describe('evaluateGpgCommand', () => {
    test('blocks --passphrase, --passphrase-file and --passphrase-fd', () => {
      for (const command of [
        'gpg --passphrase hunter2 --detach-sign --armor apache-foo-1.0.tar.gz',
        'gpg --passphrase-file pass.txt --detach-sign file',
        'gpg --passphrase-fd 0 --detach-sign file',
        "gpg --passphrase='hunter2' --detach-sign file",
        '/usr/bin/gpg --passphrase hunter2 --detach-sign file',
        '/opt/homebrew/bin/gpg2 --passphrase-fd 0 --detach-sign file',
      ]) {
        const result = evaluateGpgCommand(command);
        assertStrictEqual(result.blocked, true, command);
        assert((result.reason || '').includes('magpie-release-management'));
      }
    });

    test('blocks $GPG_PASSPHRASE', () => {
      assertStrictEqual(evaluateGpgCommand('gpg --detach-sign "$GPG_PASSPHRASE"').blocked, true);
      assertStrictEqual(evaluateGpgCommand('gpg --detach-sign ${GPG_PASSPHRASE}').blocked, true);
    });

    test('passes a normal detached signature', () => {
      assertStrictEqual(
        evaluateGpgCommand('gpg --detach-sign --armor apache-foo-1.0.tar.gz').blocked,
        false
      );
      assertStrictEqual(evaluateGpgCommand('gpg --list-keys').blocked, false);
      assertStrictEqual(evaluateGpgCommand('mygpg --passphrase x').blocked, false);
      assertStrictEqual(evaluateGpgCommand('gpgconf --passphrase x').blocked, false);
    });

    test('ignores other commands that mention a passphrase', () => {
      assertStrictEqual(evaluateGpgCommand('echo "--passphrase is not used here"').blocked, false);
      assertStrictEqual(evaluateGpgCommand('git status').blocked, false);
      assertStrictEqual(evaluateGpgCommand('').blocked, false);
      assertStrictEqual(evaluateGpgCommand(null).blocked, false);
    });
  });

});
