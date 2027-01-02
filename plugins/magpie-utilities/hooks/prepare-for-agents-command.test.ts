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
import { executePrepareForAgents } from './prepare-for-agents-command.js';

function assert(condition: unknown, message?: string): void {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

describe('executePrepareForAgents', () => {
  test('runs inventory.py via launcher/magpie-python and returns stdout verbatim', async () => {
    let capturedArgv: readonly string[] = [];
    const res = await executePrepareForAgents(
      async (argv) => {
        capturedArgv = argv;
        return { exitCode: 0, stdout: '{"status":"ok"}\n', stderr: '' };
      },
      '/plugin/launcher/magpie-python',
      '/plugin/skills/prepare-for-agents/scripts/inventory.py',
      '/repo'
    );
    assert(
      JSON.stringify(capturedArgv) ===
        JSON.stringify([
          '/bin/sh',
          '/plugin/launcher/magpie-python',
          '/plugin/skills/prepare-for-agents/scripts/inventory.py',
          '/repo',
        ])
    );
    assert(res.text === '{"status":"ok"}\n');
  });

  test('rejects unexpected arguments with usage', async () => {
    const res = await executePrepareForAgents(
      async () => ({ exitCode: 0, stdout: '', stderr: '' }),
      '/plugin/launcher/magpie-python',
      '/plugin/skills/prepare-for-agents/scripts/inventory.py',
      '/repo',
      '--unknown-flag'
    );
    assert(res.text.includes('Usage: /magpie-prepare-for-agents'));
  });

  test('surfaces non-zero exit cleanly', async () => {
    const res = await executePrepareForAgents(
      async () => ({ exitCode: 2, stdout: '', stderr: 'inventory failed' }),
      '/plugin/launcher/magpie-python',
      '/plugin/skills/prepare-for-agents/scripts/inventory.py',
      '/repo'
    );
    assert(res.text.includes('exit 2'));
    assert(res.text.includes('inventory failed'));
  });
});
