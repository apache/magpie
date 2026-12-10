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

export interface AuditProgressState {
  lastTool: string;
  cleared: number;
  stillReported: number;
}

export const AUDIT_PROGRESS_ID = 'magpie-audit-finding-progress';

const AUDIT_TOOL_RE =
  /(?:^|[;&|]\s*|\s)(ruff|flake8|mypy|pylint|ty|zizmor|verum|caer)(?:\s|$)/i;

/**
 * Strips ANSI escapes, Unicode BiDi overrides, zero-width characters, and C0/C1 controls.
 */
export function sanitizeAuditText(raw: unknown, maxLen: number = 48): string {
  if (typeof raw !== 'string') return '';
  return raw
    .replace(/\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g, '')
    .replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '')
    .replace(/\x1b[@-Z\\-_]/g, '')
    .replace(/[\u202A-\u202E\u2066-\u2069\u200E\u200F\u061C\u2028\u2029]/g, '')
    .replace(/[\u200B-\u200D\uFEFF\u2060\u00AD\uFE00-\uFE0F]/g, '')
    .replace(/[\r\n\t]+/g, ' ')
    .replace(/[\x00-\x1f\x7f-\x9f]/g, '')
    .replace(/ {2,}/g, ' ')
    .trim()
    .slice(0, maxLen);
}

/**
 * Updates `audit-finding-fix` progress state from an `<audit-tool>` Bash invocation result.
 */
export function observeAuditToolResult(
  command: unknown,
  exitCode: unknown,
  prev: AuditProgressState | null
): { nextState: AuditProgressState | null; changed: boolean } {
  if (typeof command !== 'string') {
    return { nextState: prev, changed: false };
  }
  const match = AUDIT_TOOL_RE.exec(command);
  if (!match?.[1]) {
    return { nextState: prev, changed: false };
  }
  const tool = sanitizeAuditText(match[1].toLowerCase(), 24);
  if (!tool) {
    return { nextState: prev, changed: false };
  }

  const base: AuditProgressState = prev ?? {
    lastTool: tool,
    cleared: 0,
    stillReported: 0,
  };
  const code = typeof exitCode === 'number' ? exitCode : 0;
  return {
    nextState: {
      lastTool: tool,
      cleared: code === 0 ? base.cleared + 1 : base.cleared,
      stillReported: code === 0 ? base.stillReported : base.stillReported + 1,
    },
    changed: true,
  };
}

/**
 * Formats the `AbovePrompt` progress band for an active `audit-finding-fix` session.
 */
export function formatAuditProgressAbovePrompt(
  state: AuditProgressState | null
): { id: string; text: string } | null {
  if (!state || (state.cleared === 0 && state.stillReported === 0)) {
    return null;
  }
  return {
    id: AUDIT_PROGRESS_ID,
    text: `audit-finding-fix (${state.lastTool}): ${state.cleared} cleared · ${state.stillReported} still reported`,
  };
}

/**
 * Registers the `audit-finding-fix` `AbovePrompt` progress band hooks.
 */
export function register(on: any): void {
  let localAuditState: AuditProgressState | null = null;

  on('session.start', () => {
    localAuditState = null;
  });

  on('tool.call', { tool: 'Bash' }, async ($: any, e: any, next: any) => {
    const result = typeof next === 'function' ? await next(e) : undefined;
    const exitCode =
      typeof result?.exitCode === 'number'
        ? result.exitCode
        : typeof result?.code === 'number'
          ? result.code
          : 0;
    const observed = observeAuditToolResult(e?.command, exitCode, localAuditState);
    if (observed.changed) {
      localAuditState = observed.nextState;
      try {
        $.ui.invalidate({ component: 'AbovePrompt' });
      } catch {
        // $.ui may be absent in mock harnesses
      }
    }
    return result;
  });

  on('ui.render', { component: 'AbovePrompt' }, (_$: any, _e: any, next: any) => {
    const rendered = formatAuditProgressAbovePrompt(localAuditState);
    if (rendered) {
      return rendered;
    }
    if (typeof next === 'function') {
      return next();
    }
  });
}

export default register;
