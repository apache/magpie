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

export interface ProcessRunResult {
  exitCode: number;
  stdout: string;
  stderr: string;
}

export type ProcessRunner = (
  argv: readonly string[],
  init?: { cwd?: string; env?: Record<string, string>; timeoutMs?: number }
) => Promise<ProcessRunResult>;

const PROCESS_TIMEOUT_MS = 30_000;
const SAFE_TOKEN = /^[a-z0-9][a-z0-9-]{0,63}$/;

function joinPath(...parts: string[]): string {
  return parts
    .filter((p) => p.length > 0)
    .map((p, idx) => (idx === 0 ? p.replace(/[\\/]+$/, '') : p.replace(/^[\\/]+|[\\/]+$/g, '')))
    .join('/');
}

/**
 * Parse raw command arguments into `setup_preflight.welcome` subcommand tokens.
 */
export function parseWelcomeArgs(rawArgs?: string): string[] | { error: string } {
  const trimmed = (rawArgs || '').trim();
  if (!trimmed) {
    return ['show', '--family', 'general'];
  }
  const [first, second] = trimmed.split(/\s+/);
  if (first === 'list' && second === undefined) {
    return ['list'];
  }
  if (first === 'enable' && typeof second === 'string' && SAFE_TOKEN.test(second) && trimmed.split(/\s+/).length === 2) {
    return ['enable', '--family', second];
  }
  if (typeof first === 'string' && second === undefined && SAFE_TOKEN.test(first)) {
    return ['show', '--family', first];
  }
  return {
    error: 'Usage: /magpie-welcome-guide [<family> | list | enable <family>]',
  };
}

/**
 * Executes `setup_preflight.welcome` deterministically via `bin/magpie-python`.
 */
export async function executeWelcomeGuide(
  runProcess: ProcessRunner,
  pluginDir: string,
  workspaceDir: string,
  rawArgs?: string
): Promise<{ text: string }> {
  const parsed = parseWelcomeArgs(rawArgs);
  if ('error' in parsed) {
    return { text: parsed.error };
  }

  const magpiePython = joinPath(pluginDir, 'launcher', 'magpie-python');
  const setupSkillDir = joinPath(pluginDir, 'skills', 'setup');
  const runInit = {
    cwd: workspaceDir,
    env: {
      PYTHONIOENCODING: 'utf-8',
      PYTHONPATH: setupSkillDir,
    },
    timeoutMs: PROCESS_TIMEOUT_MS,
  };

  try {
    const result = await runProcess(
      ['/bin/sh', magpiePython, '-P', '-m', 'setup_preflight.welcome', ...parsed],
      runInit
    );
    if (result.exitCode === 0 && result.stdout) {
      return { text: result.stdout };
    }
    const detail = (result.stderr || result.stdout || '').trim();
    return {
      text: `⚠️ Apache Magpie: /magpie-welcome-guide failed (exit ${result.exitCode})${detail ? `: ${detail}` : ''}`,
    };
  } catch (err: any) {
    const msg = err instanceof Error ? err.message : String(err);
    return {
      text: `⚠️ Apache Magpie: Failed to run /magpie-welcome-guide: ${msg}`,
    };
  }
}
