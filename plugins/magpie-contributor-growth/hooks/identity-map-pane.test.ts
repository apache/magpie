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
  IDENTITY_MAP_PANE_ID,
  buildStagedIdentityAction,
  cycleRowCandidate,
  defaultDecisionForGrade,
  handleIdentityMapCommand,
  handleIdentityMapPress,
  handleRenderIdentityMapPane,
  loadIdentityMapQueue,
  moveIdentityCursor,
  parseIdentityMapQueue,
  renderIdentityMapLines,
  setRowDecision,
} from './identity-map-pane.js';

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

describe('identity-map-pane', () => {
  test('defaultDecisionForGrade matches SKILL.md Step 2b rules', () => {
    assertEqual(defaultDecisionForGrade('verified', 'standalone'), 'accept');
    assertEqual(defaultDecisionForGrade('self-declared', 'nomination'), 'accept');
    assertEqual(defaultDecisionForGrade('name-match', 'standalone'), 'reject');
    assertEqual(defaultDecisionForGrade('unknown', 'standalone'), 'ask-contributor');
    assertEqual(defaultDecisionForGrade('unknown', 'nomination'), 'leave-unknown');
  });

  test('parseIdentityMapQueue rejects invalid GitHub handles and sanitizes fields', () => {
    assertEqual(parseIdentityMapQueue(null), null);
    assertEqual(parseIdentityMapQueue({ githubHandle: '../bad' }), null);

    const state = parseIdentityMapQueue({
      githubHandle: 'priya-dev',
      displayName: 'Priya\x1b[31m S\u202E',
      context: 'nomination',
      notSearched: ['Discord (no tool)'],
      rows: [
        {
          channel: 'Slack',
          handle: '@priya',
          source: 'slack profile',
          grade: 'verified',
        },
        {
          channel: 'Discord',
          handle: 'priya_s / priya.dev',
          candidates: ['priya_s', 'priya.dev'],
          source: 'display-name',
          grade: 'name-match',
        },
        {
          channel: 'LinkedIn',
          handle: '',
          source: 'not found',
          grade: 'unknown',
          decision: 'ask-contributor',
        },
      ],
    });

    assertOk(state);
    assertEqual(state.githubHandle, 'priya-dev');
    assertEqual(state.displayName, 'Priya S');
    assertEqual(state.rows.length, 3);
    assertEqual(state.rows[0]?.decision, 'accept');
    assertEqual(state.rows[1]?.decision, 'reject');
    assertEqual(state.rows[1]?.selectedCandidate, 'priya_s');
    assertEqual(state.rows[2]?.decision, 'leave-unknown');
  });

  test('cursor movement, decision updates, and candidate cycling work', () => {
    const initial = parseIdentityMapQueue({
      githubHandle: 'priya-dev',
      context: 'standalone',
      rows: [
        { channel: 'Slack', handle: '@priya', source: 'profile', grade: 'verified' },
        {
          channel: 'Discord',
          handle: 'priya_s / priya.dev',
          candidates: ['priya_s', 'priya.dev'],
          source: 'search',
          grade: 'name-match',
        },
      ],
    });
    assertOk(initial);

    let state = moveIdentityCursor(initial, -1);
    assertEqual(state.cursor, 0);

    state = moveIdentityCursor(state, 1);
    assertEqual(state.cursor, 1);

    state = cycleRowCandidate(state);
    assertEqual(state.rows[1]?.selectedCandidate, 'priya.dev');

    state = setRowDecision(state, 'accept');
    assertEqual(state.rows[1]?.decision, 'accept');

    const staged = buildStagedIdentityAction(state);
    assertEqual(staged.decisions[1]?.handle, 'priya.dev');
    assertEqual(staged.decisions[1]?.decision, 'accept');

    const lines = renderIdentityMapLines(state);
    assertOk(lines.some((l) => l.includes('Identity map for @priya-dev')));
    assertOk(lines.some((l) => l.includes('priya.dev')));

    state = setRowDecision(state, 'edit');
    assertEqual(state.rows[1]?.decision, 'edit');
    assertEqual(buildStagedIdentityAction(state).decisions[1]?.decision, 'edit');
  });

  test('loadIdentityMapQueue loads valid file and exported handlers are callable', async () => {
    assertEqual(await loadIdentityMapQueue(undefined, '/tmp'), null);

    const mockFs = {
      read: async () =>
        JSON.stringify({
          githubHandle: 'priya-dev',
          context: 'standalone',
          rows: [{ channel: 'Slack', handle: '@priya', source: 'profile', grade: 'verified' }],
        }),
    };
    const loaded = await loadIdentityMapQueue(mockFs, '/tmp');
    assertOk(loaded);
    assertEqual(loaded.githubHandle, 'priya-dev');

    assertEqual(typeof handleIdentityMapCommand, 'function');
    assertEqual(typeof handleRenderIdentityMapPane, 'function');
    assertEqual(typeof handleIdentityMapPress, 'function');
    assertEqual(IDENTITY_MAP_PANE_ID, 'magpie-identity-map-pane');
  });
});
