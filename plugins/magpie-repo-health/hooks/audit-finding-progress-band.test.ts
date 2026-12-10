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
  AUDIT_PROGRESS_ID,
  formatAuditProgressAbovePrompt,
  observeAuditToolResult,
  sanitizeAuditText,
} from './audit-finding-progress-band.js';

function assertEqual<T>(actual: T, expected: T, msg?: string): void {
  if (actual !== expected) {
    throw new Error(`${msg ?? 'assertEqual'}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

function assertOk(cond: unknown, msg?: string): asserts cond {
  if (!cond) {
    throw new Error(msg ?? 'assertOk failed');
  }
}

describe('audit-finding-progress-band', () => {
  test('sanitizeAuditText strips ANSI, BiDi, and control characters', () => {
    assertEqual(sanitizeAuditText('ruff\x1b[31m\u202E\n'), 'ruff');
  });

  test('observeAuditToolResult tracks CLEARED and STILL REPORTED counts', () => {
    const first = observeAuditToolResult('uv run ruff check src/app.py', 0, null);
    assertOk(first.changed);
    assertOk(first.nextState);
    assertEqual(first.nextState.cleared, 1);
    assertEqual(first.nextState.stillReported, 0);

    const second = observeAuditToolResult('uv run mypy src/app.py', 1, first.nextState);
    assertOk(second.changed);
    assertEqual(second.nextState?.lastTool, 'mypy');
    assertEqual(second.nextState?.cleared, 1);
    assertEqual(second.nextState?.stillReported, 1);

    const band = formatAuditProgressAbovePrompt(second.nextState);
    assertOk(band);
    assertEqual(band.id, AUDIT_PROGRESS_ID);
    assertEqual(band.text, 'audit-finding-fix (mypy): 1 cleared · 1 still reported');
  });
});
