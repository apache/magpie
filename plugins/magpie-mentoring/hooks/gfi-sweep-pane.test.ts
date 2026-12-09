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
  applyGfiSweepKey,
  filteredGfiCandidates,
  INITIAL_GFI_SWEEP_STATE,
  parseGfiSweepPayload,
  serializeGfiDecisions,
  summarizeGfiDecisions,
} from './gfi-sweep-pane.js';
import type { GfiSweepState } from './types.js';

function assert(condition: unknown, message?: string): asserts condition {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

function sampleState(): GfiSweepState {
  return {
    candidates: [
      { number: 11, title: 'Add unit test', bucket: 'READY', gapNote: '', decision: 'undecided' },
      { number: 12, title: 'Clarify docs', bucket: 'NEAR-MISS', gapNote: 'G3', decision: 'undecided' },
      { number: 13, title: 'Large refactor', bucket: 'SKIP', gapNote: 'G1', decision: 'undecided' },
    ],
    cursor: 0,
    bucketFilter: 'all',
    confirmed: false,
  };
}

describe('gfi-sweep-pane', () => {
  test('handles empty state safely', () => {
    const next = applyGfiSweepKey(INITIAL_GFI_SWEEP_STATE, 'i');
    assert(JSON.stringify(next) === JSON.stringify(INITIAL_GFI_SWEEP_STATE));
  });

  test('parses GFI sweep JSON payload and serializes confirmed decisions', () => {
    const parsed = parseGfiSweepPayload(
      JSON.stringify({
        issues: [
          { number: 11, title: 'Add unit test', bucket: 'READY' },
          { number: 12, title: 'Clarify docs', bucket: 'NEAR-MISS', gapNote: 'G3' },
        ],
      })
    );
    assert(parsed !== null && parsed.length === 2);
    assert(parsed[0]?.bucket === 'READY');
    assert(parsed[1]?.bucket === 'NEAR-MISS');

    let state: GfiSweepState = { ...INITIAL_GFI_SWEEP_STATE, candidates: parsed };
    state = applyGfiSweepKey(state, 'i');
    state = applyGfiSweepKey(state, 's');
    state = applyGfiSweepKey(state, 'Enter');
    const serialized = JSON.parse(serializeGfiDecisions(state));
    assert(serialized.confirmed === true);
    assert(JSON.stringify(serialized.include) === JSON.stringify([11]));
    assert(JSON.stringify(serialized.skip) === JSON.stringify([12]));
  });

  test('marks include/skip and cycles bucket filters', () => {
    let state = sampleState();
    state = applyGfiSweepKey(state, 'i');
    assert(state.candidates[0]?.decision === 'include');
    assert(state.cursor === 1);

    state = applyGfiSweepKey(state, 's');
    assert(state.candidates[1]?.decision === 'skip');
    assert(
      JSON.stringify(summarizeGfiDecisions(state)) ===
        JSON.stringify({
          undecided: 1,
          include: 1,
          skip: 1,
        })
    );

    state = applyGfiSweepKey(state, 'f');
    assert(state.bucketFilter === 'READY');
    assert(filteredGfiCandidates(state).length === 1);
  });
});
