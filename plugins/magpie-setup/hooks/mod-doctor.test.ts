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
import { executeMagpieModDoctor } from './mod-doctor.js';
import type { ProcessRunner } from './status-command.js';

function assertStrictEqual(actual: unknown, expected: unknown, message?: string): void {
  if (actual !== expected) {
    throw new Error(message || `Expected ${JSON.stringify(expected)} but got ${JSON.stringify(actual)}`);
  }
}

describe('magpie-mod-doctor command', () => {
  const workspaceDir = '/test/workspace';
  const scriptPath = '/test/plugin/skills/isolated-setup-verify/scripts/inspect_mods.py';
  const launcherPath = '/test/plugin/launcher/magpie-python';

  test('runs inspect_mods.py via launcher in markdown mode by default', async () => {
    const calls: Array<{ argv: readonly string[]; init?: unknown }> = [];
    const runner: ProcessRunner = async (argv, init) => {
      calls.push({ argv, init });
      return { exitCode: 0, stdout: '## Apache Magpie Mod Doctor — ✔ clean\n', stderr: '' };
    };

    const res = await executeMagpieModDoctor(runner, launcherPath, scriptPath, workspaceDir);
    assertStrictEqual(res.text, '## Apache Magpie Mod Doctor — ✔ clean');
    assertStrictEqual(calls.length, 1);
    assertStrictEqual(
      JSON.stringify(calls[0]?.argv),
      JSON.stringify(['/bin/sh', launcherPath, scriptPath, '--format', 'md', '--repo', workspaceDir])
    );
  });

  test('passes --format json --pretty when --format json or --json is supplied', async () => {
    const calls: Array<{ argv: readonly string[] }> = [];
    const runner: ProcessRunner = async (argv) => {
      calls.push({ argv });
      return { exitCode: 0, stdout: '{"verdict":"clean"}\n', stderr: '' };
    };

    const res = await executeMagpieModDoctor(runner, launcherPath, scriptPath, workspaceDir, '--format json');
    assertStrictEqual(res.text, '{"verdict":"clean"}');
    assertStrictEqual(
      JSON.stringify(calls[0]?.argv),
      JSON.stringify(['/bin/sh', launcherPath, scriptPath, '--format', 'json', '--pretty', '--repo', workspaceDir])
    );
  });

  test('returns fail-safe diagnostic text when launcher exits non-zero or throws', async () => {
    const failRunner: ProcessRunner = async () => ({
      exitCode: 1,
      stdout: '',
      stderr: 'missing python 3.14',
    });
    const res1 = await executeMagpieModDoctor(failRunner, launcherPath, scriptPath, workspaceDir);
    assertStrictEqual(res1.text.includes('missing python 3.14'), true);

    const throwRunner: ProcessRunner = async () => {
      throw new Error('spawn failed');
    };
    const res2 = await executeMagpieModDoctor(throwRunner, launcherPath, scriptPath, workspaceDir);
    assertStrictEqual(res2.text.includes('spawn failed'), true);
  });
});
