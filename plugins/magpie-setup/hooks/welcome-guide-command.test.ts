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
import { executeWelcomeGuide, parseWelcomeArgs } from './welcome-guide-command.js';

describe('parseWelcomeArgs', () => {
  it('defaults to show general when empty', () => {
    assert.deepEqual(parseWelcomeArgs(''), ['show', 'general']);
    assert.deepEqual(parseWelcomeArgs('   '), ['show', 'general']);
  });

  it('parses list, show <family>, and enable <family>', () => {
    assert.deepEqual(parseWelcomeArgs('list'), ['list']);
    assert.deepEqual(parseWelcomeArgs('security'), ['show', 'security']);
    assert.deepEqual(parseWelcomeArgs('enable security'), ['enable', 'security']);
  });

  it('rejects invalid or flag-like arguments', () => {
    const res = parseWelcomeArgs('--bad');
    assert.ok('error' in res);
  });
});

describe('executeWelcomeGuide', () => {
  it('runs bin/magpie-python with setup_preflight.welcome and returns stdout verbatim', async () => {
    let capturedArgv: readonly string[] = [];
    let capturedEnv: Record<string, string> | undefined;
    const res = await executeWelcomeGuide(
      async (argv, init) => {
        capturedArgv = argv;
        capturedEnv = init?.env;
        return { exitCode: 0, stdout: '# Welcome to Magpie\n', stderr: '' };
      },
      '/plugin',
      '/repo',
      'security'
    );
    assert.deepEqual(capturedArgv, [
      'sh',
      '/plugin/launcher/magpie-python',
      '-P',
      '-m',
      'setup_preflight.welcome',
      'show',
      'security',
    ]);
    assert.equal(capturedEnv?.PYTHONPATH, '/plugin/skills/setup');
    assert.equal(res.text, '# Welcome to Magpie\n');
  });

  it('surfaces non-zero exit cleanly', async () => {
    const res = await executeWelcomeGuide(
      async () => ({ exitCode: 1, stdout: '', stderr: 'unknown guide' }),
      '/plugin',
      '/repo',
      'unknown-family'
    );
    assert.match(res.text, /exit 1/);
    assert.match(res.text, /unknown guide/);
  });
});
