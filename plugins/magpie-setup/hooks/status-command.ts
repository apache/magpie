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

export interface PythonCommandOptions {
  scriptLabel: string;
  fallbackHint: string;
}

/**
 * Executes a Python 3.14 skill script through the plugin's own launcher
 * (`/bin/sh <plugin>/launcher/magpie-python`) with `--format md|json` support.
 */
export async function executeMagpiePythonCommand(
  runProcess: ProcessRunner,
  launcherPath: string,
  scriptPath: string,
  workspaceDir: string,
  rawArgs: string | undefined,
  options: PythonCommandOptions
): Promise<{ text: string }> {
  const args = (rawArgs || '').trim();
  const isJson = /(?:--format[=\s]+json|--json)(?:\s|$)/i.test(args);

  const collectorArgs: string[] = isJson
    ? [scriptPath, '--format', 'json', '--pretty', '--repo', workspaceDir]
    : [scriptPath, '--format', 'md', '--repo', workspaceDir];

  const runInit = {
    cwd: workspaceDir,
    env: { PYTHONIOENCODING: 'utf-8' },
    timeoutMs: PROCESS_TIMEOUT_MS,
  };

  let result: ProcessRunResult | undefined;
  let executionError: Error | undefined;

  try {
    result = await runProcess(['/bin/sh', launcherPath, ...collectorArgs], runInit);
  } catch (err: any) {
    executionError = err instanceof Error ? err : new Error(String(err));
  }

  if (result && result.exitCode === 0) {
    return { text: result.stdout.trimEnd() };
  }

  const errorLines = [
    `⚠️ Apache Magpie: Unable to execute ${options.scriptLabel}.`,
  ];
  if (result?.stderr?.trim()) {
    errorLines.push(`Error: ${result.stderr.trim()}`);
  } else if (executionError?.message) {
    errorLines.push(`Error: ${executionError.message}`);
  }
  errorLines.push(options.fallbackHint);

  return { text: errorLines.join('\n\n') };
}

/**
 * Executes collect_status.py through the plugin's own launcher
 * (`/bin/sh <plugin>/launcher/magpie-python`), the Python 3.14 every Magpie tool runs on.
 * A bare `python3` from PATH can be older, and the collector uses 3.14 syntax.
 */
export async function executeMagpieStatus(
  runProcess: ProcessRunner,
  launcherPath: string,
  scriptPath: string,
  workspaceDir: string,
  rawArgs?: string
): Promise<{ text: string }> {
  return executeMagpiePythonCommand(runProcess, launcherPath, scriptPath, workspaceDir, rawArgs, {
    scriptLabel: 'deterministic status collector (`collect_status.py`)',
    fallbackHint:
      'The collector runs on Python 3.14 through the plugin\'s `launcher/magpie-python` launcher: run `uv python install 3.14` if the error names no interpreter, or invoke the full workflow via `/magpie-setup:status`.',
  });
}

export default executeMagpieStatus;
