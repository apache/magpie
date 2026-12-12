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
  applyMergeCandidateKey,
  filteredCandidates,
  INITIAL_MERGE_CANDIDATES_STATE,
  parseQuickMergeScreenPayload,
  serializeMergeDecisions,
  summarizeMergeDecisions,
  type MergeCandidatesState,
} from './merge-candidates-pane.js';

function assert(condition: unknown, message?: string): asserts condition {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

function sampleState(): MergeCandidatesState {
  return {
    candidates: [
      {
        number: 101,
        title: 'docs: fix typo in README',
        bucket: 'ready-to-merge',
        diffSummary: '1 file, +1/-1',
        decision: 'undecided',
      },
      {
        number: 102,
        title: 'test: add edge case',
        bucket: 'needs-approval',
        diffSummary: '1 file, +12/-0',
        decision: 'undecided',
      },
    ],
    cursor: 0,
    bucketFilter: 'all',
    showDiff: false,
    confirmed: false,
  };
}

describe('merge-candidates-pane', () => {
  test('handles empty state safely', () => {
    const next = applyMergeCandidateKey(INITIAL_MERGE_CANDIDATES_STATE, 'a');
    assert(JSON.stringify(next) === JSON.stringify(INITIAL_MERGE_CANDIDATES_STATE));
  });

  test('parses quick-merge screen JSON payload and serializes confirmed decisions', () => {
    const parsed = parseQuickMergeScreenPayload(
      JSON.stringify({
        ready: [{ number: 101, title: 'docs: typo', diffSummary: '1 file' }],
        needs_approval: [{ number: 102, title: 'test: case', diffSummary: '1 file' }],
      })
    );
    assert(parsed !== null && parsed.length === 2);
    assert(parsed[0]?.bucket === 'ready-to-merge');
    assert(parsed[1]?.bucket === 'needs-approval');

    let state: MergeCandidatesState = { ...INITIAL_MERGE_CANDIDATES_STATE, candidates: parsed };
    state = applyMergeCandidateKey(state, 'a');
    state = applyMergeCandidateKey(state, 'Enter');
    const serialized = JSON.parse(serializeMergeDecisions(state));
    assert(serialized.confirmed === true);
    assert(JSON.stringify(serialized.approve) === JSON.stringify([101]));
  });

  test('marks approve/skip and advances cursor', () => {
    let state = sampleState();
    state = applyMergeCandidateKey(state, 'a');
    assert(state.candidates[0]?.decision === 'approve');
    assert(state.cursor === 1);

    state = applyMergeCandidateKey(state, 's');
    assert(state.candidates[1]?.decision === 'skip');
    assert(
      JSON.stringify(summarizeMergeDecisions(state)) ===
        JSON.stringify({
          undecided: 0,
          approve: 1,
          skip: 1,
        })
    );
  });

  test('toggles diff view and cycles bucket filters', () => {
    let state = sampleState();
    state = applyMergeCandidateKey(state, 'v');
    assert(state.showDiff === true);

    state = applyMergeCandidateKey(state, 'f');
    assert(state.bucketFilter === 'ready-to-merge');
    assert(state.showDiff === false);
    assert(filteredCandidates(state).length === 1);

    state = applyMergeCandidateKey(state, 'f');
    assert(state.bucketFilter === 'needs-approval');
    assert(filteredCandidates(state).length === 1);

    state = applyMergeCandidateKey(state, 'f');
    assert(state.bucketFilter === 'all');
  });
});
