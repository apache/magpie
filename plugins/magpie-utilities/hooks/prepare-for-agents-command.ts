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

import type { ProcessRunner } from './skills-command.js';

const PROCESS_TIMEOUT_MS = 30_000;

/**
 * Executes `prepare-for-agents/scripts/inventory.py` deterministically via `launcher/magpie-python`.
 */
export async function executePrepareForAgents(
  runProcess: ProcessRunner,
  launcherPath: string,
  scriptPath: string,
  workspaceDir: string,
  rawArgs?: string
): Promise<{ text: string }> {
  const args = (rawArgs || '').trim();
  if (args && !/^(--json|--format[=\s]+json)$/i.test(args)) {
    return {
      text: 'Usage: /magpie-prepare-for-agents [--json]',
    };
  }

  try {
    const result = await runProcess(['sh', launcherPath, scriptPath, workspaceDir], {
      cwd: workspaceDir,
      env: { PYTHONIOENCODING: 'utf-8' },
      timeoutMs: PROCESS_TIMEOUT_MS,
    });
    if (result.exitCode === 0 && result.stdout) {
      return { text: result.stdout };
    }
    const detail = (result.stderr || result.stdout || '').trim();
    return {
      text: `⚠️ Apache Magpie: /magpie-prepare-for-agents failed (exit ${result.exitCode})${detail ? `: ${detail}` : ''}`,
    };
  } catch (err: any) {
    const msg = err instanceof Error ? err.message : String(err);
    return {
      text: `⚠️ Apache Magpie: Failed to run /magpie-prepare-for-agents: ${msg}`,
    };
  }
}
