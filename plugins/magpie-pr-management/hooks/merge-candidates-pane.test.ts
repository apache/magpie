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

import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  applyMergeCandidateKey,
  filteredCandidates,
  INITIAL_MERGE_CANDIDATES_STATE,
  summarizeMergeDecisions,
  type MergeCandidatesState,
} from './merge-candidates-pane.js';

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
  it('handles empty state safely', () => {
    const next = applyMergeCandidateKey(INITIAL_MERGE_CANDIDATES_STATE, 'a');
    assert.deepEqual(next, INITIAL_MERGE_CANDIDATES_STATE);
  });

  it('marks approve/skip and advances cursor', () => {
    let state = sampleState();
    state = applyMergeCandidateKey(state, 'a');
    assert.equal(state.candidates[0].decision, 'approve');
    assert.equal(state.cursor, 1);

    state = applyMergeCandidateKey(state, 's');
    assert.equal(state.candidates[1].decision, 'skip');
    assert.deepEqual(summarizeMergeDecisions(state), {
      undecided: 0,
      approve: 1,
      skip: 1,
    });
  });

  it('toggles diff view and cycles bucket filters', () => {
    let state = sampleState();
    state = applyMergeCandidateKey(state, 'v');
    assert.equal(state.showDiff, true);

    state = applyMergeCandidateKey(state, 'f');
    assert.equal(state.bucketFilter, 'ready-to-merge');
    assert.equal(state.showDiff, false);
    assert.equal(filteredCandidates(state).length, 1);

    state = applyMergeCandidateKey(state, 'f');
    assert.equal(state.bucketFilter, 'needs-approval');
    assert.equal(filteredCandidates(state).length, 1);

    state = applyMergeCandidateKey(state, 'f');
    assert.equal(state.bucketFilter, 'all');
  });

  it('sets confirmed on Enter', () => {
    const state = applyMergeCandidateKey(sampleState(), 'Enter');
    assert.equal(state.confirmed, true);
  });
});
