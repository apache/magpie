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
  formatReassessAbovePromptText,
  observeReassessWrite,
  sanitizeReassessText,
} from './reassess-progress-band.js';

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

describe('reassess-progress-band', () => {
  test('sanitizeReassessText strips ANSI, BiDi, and control characters', () => {
    const cleaned = sanitizeReassessText('still-fails\x1b[31m\u202E\n');
    assertEqual(cleaned, 'still-fails');
  });

  test('observeReassessWrite tracks verdict.json writes and clears on summary', () => {
    const first = observeReassessWrite(
      '/tmp/pilot-2026-05-13/AIRFLOW-123/verdict.json',
      JSON.stringify({ classification: 'still-fails-same' }),
      null
    );
    assertOk(first.changed);
    assertOk(first.nextState);
    assertEqual(first.nextState.campaignId, 'pilot-2026-05-13');
    assertEqual(first.nextState.completed, 1);
    assertEqual(first.nextState.counts['still-fails-same'], 1);

    const text = formatReassessAbovePromptText(first.nextState);
    assertEqual(text, 'reassess (pilot-2026-05-13): 1 done · AIRFLOW-123 (still-fails-same)');

    const summary = observeReassessWrite(
      '/tmp/pilot-2026-05-13/summary.json',
      '{}',
      first.nextState
    );
    assertOk(summary.changed);
    assertEqual(summary.nextState?.done, true);
    assertEqual(formatReassessAbovePromptText(summary.nextState), null);
  });
});
