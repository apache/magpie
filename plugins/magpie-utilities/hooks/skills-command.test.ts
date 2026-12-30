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
  executeMagpieSkills,
  joinPath,
  type ProcessRunner,
  type ProcessRunResult,
} from './skills-command.js';

function assert(condition: any, message?: string): void {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

function assertStrictEqual(actual: any, expected: any, message?: string): void {
  if (actual !== expected) {
    throw new Error(message || `Expected ${JSON.stringify(expected)} but got ${JSON.stringify(actual)}`);
  }
}

function assertDeepStrictEqual(actual: any, expected: any): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`Expected deep equality: ${JSON.stringify(expected)} !== ${JSON.stringify(actual)}`);
  }
}

describe('magpie-skills mod command (Pilot 3)', () => {
  const workspaceDir = '/test/workspace';
  const launcherPath = '/test/plugin/launcher/magpie-python';
  const scriptPath = '/test/plugin/skills/list-skills/scripts/list_skills.py';
  const MOCK_SKILLS_OUTPUT =
    'Skills installed for this repository (74 total)\n==================================================\n\nsetup/ (8)\n  setup  Install, update, or verify Apache Magpie';
  const MOCK_VERBOSE_OUTPUT =
    'Skills installed for this repository (74 total)\n==================================================\n\nsetup/ (8)\n  setup\n      Install, update, or verify Apache Magpie';

  describe('joinPath helper', () => {
    test('normalizes single and multiple path segments without node:path', () => {
      assertStrictEqual(joinPath(), '.');
      assertStrictEqual(joinPath(''), '.');
      assertStrictEqual(joinPath('a', 'b', 'c'), 'a/b/c');
      assertStrictEqual(joinPath('a/', '/b/', '/c'), 'a/b/c');
      assertStrictEqual(joinPath('/root', 'dir', 'file.txt'), '/root/dir/file.txt');
      assertStrictEqual(joinPath('a', '..', 'b'), 'b');
      assertStrictEqual(joinPath('a', '.', 'b'), 'a/b');
      assertStrictEqual(joinPath('a/b/c', '../..'), 'a');
    });
  });

  describe('executeMagpieSkills logic', () => {
    test('invokes the plugin launcher once with default workspace repo passed to --root', async () => {
      const calls: Array<{ argv: readonly string[]; init?: any }> = [];
      const runner: ProcessRunner = async (argv, init) => {
        calls.push({ argv, init });
        return { exitCode: 0, stdout: MOCK_SKILLS_OUTPUT, stderr: '' };
      };

      const result = await executeMagpieSkills(runner, launcherPath, scriptPath, workspaceDir);
      assertStrictEqual(result.text, MOCK_SKILLS_OUTPUT);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0]?.argv, [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        workspaceDir,
      ]);
      assertStrictEqual(calls[0]?.init?.cwd, workspaceDir);
      assertStrictEqual(calls[0]?.init?.env?.PYTHONIOENCODING, 'utf-8');
      assertStrictEqual(calls[0]?.init?.timeoutMs, 30_000);
    });

    test('honors --verbose flag', async () => {
      const calls: Array<{ argv: readonly string[] }> = [];
      const runner: ProcessRunner = async (argv) => {
        calls.push({ argv });
        return { exitCode: 0, stdout: MOCK_VERBOSE_OUTPUT, stderr: '' };
      };

      const result = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        '--verbose'
      );
      assertStrictEqual(result.text, MOCK_VERBOSE_OUTPUT);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0]?.argv, [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        workspaceDir,
        '--verbose',
      ]);
    });

    test('honors -v shorthand flag and case-insensitivity', async () => {
      const calls: Array<{ argv: readonly string[] }> = [];
      const runner: ProcessRunner = async (argv) => {
        calls.push({ argv });
        return { exitCode: 0, stdout: MOCK_VERBOSE_OUTPUT, stderr: '' };
      };

      const result1 = await executeMagpieSkills(runner, launcherPath, scriptPath, workspaceDir, '-v');
      assertStrictEqual(result1.text, MOCK_VERBOSE_OUTPUT);

      const result2 = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        '--VERBOSE'
      );
      assertStrictEqual(result2.text, MOCK_VERBOSE_OUTPUT);
      assertStrictEqual(calls.length, 2);
    });

    test('honors --root custom path argument', async () => {
      const customRoot = '/custom/repo/path';
      const calls: Array<{ argv: readonly string[]; init?: any }> = [];
      const runner: ProcessRunner = async (argv, init) => {
        calls.push({ argv, init });
        return { exitCode: 0, stdout: MOCK_SKILLS_OUTPUT, stderr: '' };
      };

      const result = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        `--root ${customRoot}`
      );
      assertStrictEqual(result.text, MOCK_SKILLS_OUTPUT);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0]?.argv, [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        customRoot,
      ]);
      assertStrictEqual(calls[0]?.init?.cwd, workspaceDir);
    });

    test('honors --root custom path argument with spaces and double quotes', async () => {
      const customRootWithSpaces = 'C:\\Users\\Jane Doe\\Projects\\repo';
      const calls: Array<{ argv: readonly string[]; init?: any }> = [];
      const runner: ProcessRunner = async (argv, init) => {
        calls.push({ argv, init });
        return { exitCode: 0, stdout: MOCK_SKILLS_OUTPUT, stderr: '' };
      };

      const result = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        `--root "${customRootWithSpaces}"`
      );
      assertStrictEqual(result.text, MOCK_SKILLS_OUTPUT);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0]?.argv, [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        customRootWithSpaces,
      ]);
      assertStrictEqual(calls[0]?.init?.cwd, workspaceDir);
    });

    test('honors --root custom path argument with spaces and single quotes', async () => {
      const customRootWithSpaces = '/path with spaces/my-repo';
      const calls: Array<{ argv: readonly string[]; init?: any }> = [];
      const runner: ProcessRunner = async (argv, init) => {
        calls.push({ argv, init });
        return { exitCode: 0, stdout: MOCK_SKILLS_OUTPUT, stderr: '' };
      };

      const result = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        `--root='${customRootWithSpaces}' -v`
      );
      assertStrictEqual(result.text, MOCK_SKILLS_OUTPUT);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0]?.argv, [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        customRootWithSpaces,
        '--verbose',
      ]);
      assertStrictEqual(calls[0]?.init?.cwd, workspaceDir);
    });

    test('honors --root=custom path syntax', async () => {
      const customRoot = '/custom/another-repo';
      const calls: Array<{ argv: readonly string[] }> = [];
      const runner: ProcessRunner = async (argv) => {
        calls.push({ argv });
        return { exitCode: 0, stdout: MOCK_SKILLS_OUTPUT, stderr: '' };
      };

      const result = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        `--root=${customRoot} --verbose`
      );
      assertStrictEqual(result.text, MOCK_SKILLS_OUTPUT);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0]?.argv, [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        customRoot,
        '--verbose',
      ]);
    });

    test('falls back to workspaceDir when --root is passed without path and followed by flag', async () => {
      const calls: Array<{ argv: readonly string[] }> = [];
      const runner: ProcessRunner = async (argv) => {
        calls.push({ argv });
        return { exitCode: 0, stdout: MOCK_VERBOSE_OUTPUT, stderr: '' };
      };

      const result = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        '--root --verbose'
      );
      assertStrictEqual(result.text, MOCK_VERBOSE_OUTPUT);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0]?.argv, [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        workspaceDir,
        '--verbose',
      ]);
    });

    test('honors --help and -h flags, passing --help directly to list_skills.py', async () => {
      const HELP_OUTPUT = 'usage: list_skills.py [-h] [--verbose] [--root ROOT]';
      const calls: Array<{ argv: readonly string[] }> = [];
      const runner: ProcessRunner = async (argv) => {
        calls.push({ argv });
        return { exitCode: 0, stdout: HELP_OUTPUT, stderr: '' };
      };

      const result1 = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        '--help'
      );
      assertStrictEqual(result1.text, HELP_OUTPUT);
      assertDeepStrictEqual(calls[0]?.argv, ['/bin/sh', launcherPath, scriptPath, '--help']);

      const result2 = await executeMagpieSkills(
        runner,
        launcherPath,
        scriptPath,
        workspaceDir,
        '-h'
      );
      assertStrictEqual(result2.text, HELP_OUTPUT);
      assertDeepStrictEqual(calls[1]?.argv, ['/bin/sh', launcherPath, scriptPath, '--help']);
      assertStrictEqual(calls.length, 2);
    });

    test('returns launcher diagnostic without retry when magpie-python exits non-zero', async () => {
      const calls: string[][] = [];
      const runner: ProcessRunner = async (argv) => {
        calls.push([...argv]);
        return {
          exitCode: 2,
          stdout: '',
          stderr: 'magpie-python: no trusted Python 3.14',
        };
      };

      const result = await executeMagpieSkills(runner, launcherPath, scriptPath, workspaceDir);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0], [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        workspaceDir,
      ]);
      assert(result.text.includes('magpie-python: no trusted Python 3.14'));
      assert(result.text.includes('`launcher/magpie-python` launcher'));
      assert(result.text.includes('`uv python install 3.14`'));
      assert(result.text.includes('/magpie-utilities list-skills'));
    });

    test('returns launcher diagnostic without retry when the process runner throws', async () => {
      const calls: string[][] = [];
      const runner: ProcessRunner = async (argv) => {
        calls.push([...argv]);
        throw new Error('spawn sh ENOENT');
      };

      const result = await executeMagpieSkills(runner, launcherPath, scriptPath, workspaceDir);
      assertStrictEqual(calls.length, 1);
      assertDeepStrictEqual(calls[0], [
        '/bin/sh',
        launcherPath,
        scriptPath,
        '--root',
        workspaceDir,
      ]);
      assert(result.text.includes('spawn sh ENOENT'));
      assert(result.text.includes('`launcher/magpie-python` launcher'));
      assert(result.text.includes('`uv python install 3.14`'));
      assert(result.text.includes('/magpie-utilities list-skills'));
    });
  });

  describe('Claude Code hook registration and /magpie-skills command execution', () => {
    test('registers and executes /magpie-skills returning stdout in session transcript', async ($: any, on: any) => {
      const registeredCommands: any[] = [];
      on('command.register', (_: any, e: any) => {
        registeredCommands.push(e);
        return { value: undefined };
      });

      on('session.start', () => ({ cwd: '/test/workspace' }));
      on('session.root', () => ({ value: '/test/workspace' }));

      on('process.run', (_: any, e: any) => {
        return {
          value: {
            exitCode: 0,
            stdout: MOCK_SKILLS_OUTPUT,
            stderr: '',
          },
        };
      });

      await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/test/workspace' });

      // Verify that magpie-skills was registered with immediate: true
      const reg = registeredCommands.find((c) => c.name === 'magpie-skills');
      assert(reg, 'Expected magpie-skills command to be registered');
      assertStrictEqual(reg.name, 'magpie-skills');
      assertStrictEqual(reg.immediate, true);

      // Verify command execution
      const answer = await $.command.run({ command: 'magpie-skills', args: '' });
      assertStrictEqual(answer.text, MOCK_SKILLS_OUTPUT);
    });

    test('executes /magpie-skills with --verbose returning formatted output', async ($: any, on: any) => {
      on('command.register', () => ({ value: undefined }));
      on('session.start', () => ({ cwd: '/test/workspace' }));
      on('session.root', () => ({ value: '/test/workspace' }));

      let receivedArgv: readonly string[] = [];
      on('process.run', (_: any, e: any) => {
        receivedArgv = e.argv || [];
        return {
          value: {
            exitCode: 0,
            stdout: MOCK_VERBOSE_OUTPUT,
            stderr: '',
          },
        };
      });

      await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/test/workspace' });

      const answer = await $.command.run({ command: 'magpie-skills', args: '--verbose' });
      assertStrictEqual(answer.text, MOCK_VERBOSE_OUTPUT);
      assertStrictEqual(receivedArgv[0], '/bin/sh');
      assert(String(receivedArgv[1]).endsWith('/launcher/magpie-python'), 'Expected the plugin launcher');
      assert(
        String(receivedArgv[2]).endsWith('/skills/list-skills/scripts/list_skills.py'),
        'Expected the plugin list_skills.py'
      );
      assertDeepStrictEqual(receivedArgv.slice(3), ['--root', '/test/workspace', '--verbose']);
    });

    test('ui.render mounts AbovePrompt live token meter banner when usage is active', async ($: any, on: any) => {
      on('command.register', () => ({ value: undefined }));
      on('session.start', () => ({ cwd: '/test/workspace' }));
      on('session.root', () => ({ value: '/test/workspace' }));
      on('session.usage', () => ({
        value: {
          startedAt: Date.now(),
          context: {
            tokens: 38_400,
            window: 200_000,
            percent: 19.2,
          },
          cost: { usd: 0.14 },
        },
      }));
      on('ui.render', () => ({ type: 'Box', children: [] }));

      await $.session.start({ surface: 'terminal', isInteractive: true, cwd: '/test/workspace' });

      for (const surface of ['terminal', 'desktop'] as const) {
        const ui = await $.ui.mount({
          plugin: 'magpie-utilities',
          surface,
          component: 'AbovePrompt',
          props: {},
        });
        const found = await ui.find({ type: 'Text', text: /Context Meter/ });
        assert(found, `Expected context meter banner rendered on ${surface}`);
      }
    });
  });
});
