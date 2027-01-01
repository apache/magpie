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
import { executeWelcomeGuide, parseWelcomeArgs } from './welcome-guide-command.js';

function assert(condition: unknown, message?: string): void {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

describe('parseWelcomeArgs', () => {
  test('defaults to show general when empty', () => {
    assert(JSON.stringify(parseWelcomeArgs('')) === JSON.stringify(['show', '--family', 'general']));
    assert(JSON.stringify(parseWelcomeArgs('   ')) === JSON.stringify(['show', '--family', 'general']));
  });

  test('parses list, show <family>, and enable <family>', () => {
    assert(JSON.stringify(parseWelcomeArgs('list')) === JSON.stringify(['list']));
    assert(JSON.stringify(parseWelcomeArgs('security')) === JSON.stringify(['show', '--family', 'security']));
    assert(
      JSON.stringify(parseWelcomeArgs('enable security')) ===
        JSON.stringify(['enable', '--family', 'security'])
    );
  });

  test('rejects invalid or flag-like arguments', () => {
    const res = parseWelcomeArgs('--bad');
    assert(typeof res === 'object' && res !== null && 'error' in res);
  });
});

describe('executeWelcomeGuide', () => {
  test('runs launcher/magpie-python with setup_preflight.welcome and returns stdout verbatim', async () => {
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
    assert(
      JSON.stringify(capturedArgv) ===
        JSON.stringify([
          '/bin/sh',
          '/plugin/launcher/magpie-python',
          '-P',
          '-m',
          'setup_preflight.welcome',
          'show',
          '--family',
          'security',
        ])
    );
    assert(capturedEnv?.PYTHONPATH === '/plugin/skills/setup');
    assert(res.text === '# Welcome to Magpie\n');
  });

  test('surfaces non-zero exit cleanly', async () => {
    const res = await executeWelcomeGuide(
      async () => ({ exitCode: 1, stdout: '', stderr: 'unknown guide' }),
      '/plugin',
      '/repo',
      'unknown-family'
    );
    assert(res.text.includes('exit 1'));
    assert(res.text.includes('unknown guide'));
  });
});
