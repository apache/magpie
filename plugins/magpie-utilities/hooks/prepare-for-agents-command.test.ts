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

import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { executePrepareForAgents } from './prepare-for-agents-command.js';

describe('executePrepareForAgents', () => {
  it('runs inventory.py via launcher/magpie-python and returns stdout verbatim', async () => {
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
    assert.deepEqual(capturedArgv, [
      'sh',
      '/plugin/launcher/magpie-python',
      '/plugin/skills/prepare-for-agents/scripts/inventory.py',
      '/repo',
    ]);
    assert.equal(res.text, '{"status":"ok"}\n');
  });

  it('rejects unexpected arguments with usage', async () => {
    const res = await executePrepareForAgents(
      async () => ({ exitCode: 0, stdout: '', stderr: '' }),
      '/plugin/launcher/magpie-python',
      '/plugin/skills/prepare-for-agents/scripts/inventory.py',
      '/repo',
      '--unknown-flag'
    );
    assert.match(res.text, /Usage: \/magpie-prepare-for-agents/);
  });

  it('surfaces non-zero exit cleanly', async () => {
    const res = await executePrepareForAgents(
      async () => ({ exitCode: 2, stdout: '', stderr: 'inventory failed' }),
      '/plugin/launcher/magpie-python',
      '/plugin/skills/prepare-for-agents/scripts/inventory.py',
      '/repo'
    );
    assert.match(res.text, /exit 2/);
    assert.match(res.text, /inventory failed/);
  });
});
