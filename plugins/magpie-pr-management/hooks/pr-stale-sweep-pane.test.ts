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
  buildStalePrAction,
  moveStalePrCursor,
  parseStalePrQueue,
  renderStalePrLines,
  sanitizeStalePrText,
  setStalePrDisposition,
} from './pr-stale-sweep-pane.js';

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

describe('pr-stale-sweep-pane', () => {
  test('sanitizeStalePrText strips ANSI, BiDi, and control characters', () => {
    assertEqual(sanitizeStalePrText('fix\x1b[31m\u202E PR\n'), 'fix PR');
  });

  test('parseStalePrQueue, cursor, disposition updates, and action staging work', () => {
    assertEqual(parseStalePrQueue(null), null);
    const state = parseStalePrQueue({
      items: [
        { number: 101, title: 'Old WIP PR', author: 'alice', daysInactive: 45, disposition: 'draft' },
        { number: 102, title: 'Abandoned PR', author: 'bob', daysInactive: 120 },
      ],
    });
    assertOk(state);
    assertEqual(state.items.length, 2);
    assertEqual(state.items[0]?.disposition, 'draft');
    assertEqual(state.items[1]?.disposition, 'skip');

    let next = moveStalePrCursor(state, 1);
    assertEqual(next.cursor, 1);
    next = setStalePrDisposition(next, 'close');
    assertEqual(next.items[1]?.disposition, 'close');

    const action = buildStalePrAction(next);
    assertEqual(action.decisions[0]?.disposition, 'draft');
    assertEqual(action.decisions[1]?.disposition, 'close');

    const lines = renderStalePrLines(next);
    assertOk(lines.some((l) => l.includes('Stale PR Sweep (2 PRs)')));
    assertOk(lines.some((l) => l.includes('#102')));
  });
});
