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
  applyScanCurationKey,
  filteredFindings,
  INITIAL_SCAN_CURATION_STATE,
  parseScanFindingsPayload,
  serializeScanDecisions,
  summarizeDecisions,
  type ScanCurationState,
} from './scan-curation-pane.js';

function assert(condition: unknown, message?: string): asserts condition {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

function sampleState(): ScanCurationState {
  return {
    findings: [
      { id: 'F-1', title: 'SQLi in query', severity: 'high', bucket: 'new', decision: 'undecided' },
      { id: 'F-2', title: 'Missing header', severity: 'low', bucket: 'hardening', decision: 'undecided' },
      { id: 'F-3', title: 'Path traversal', severity: 'high', bucket: 'new', decision: 'undecided' },
    ],
    cursor: 0,
    bucketFilter: 'all',
    confirmed: false,
  };
}

describe('scan-curation-pane', () => {
  test('parses scan findings payload and serializes confirmed decisions', () => {
    const parsed = parseScanFindingsPayload(
      JSON.stringify({
        findings: [
          { id: 'F-1', title: 'SQLi', severity: 'high', bucket: 'new' },
          { id: 'F-2', title: 'Header', severity: 'low', bucket: 'hardening' },
        ],
      })
    );
    assert(parsed !== null && parsed.length === 2);
    let state: ScanCurationState = { ...INITIAL_SCAN_CURATION_STATE, findings: parsed };
    state = applyScanCurationKey(state, 'i');
    state = applyScanCurationKey(state, 's');
    state = applyScanCurationKey(state, 'Enter');
    const serialized = JSON.parse(serializeScanDecisions(state));
    assert(serialized.confirmed === true);
    assert(JSON.stringify(serialized.import_as_tracker) === JSON.stringify(['F-1']));
    assert(JSON.stringify(serialized.skip) === JSON.stringify(['F-2']));
  });

  test('marks decisions and advances cursor', () => {
    let state = sampleState();
    state = applyScanCurationKey(state, 'i');
    assert(state.findings[0]?.decision === 'import-as-tracker');
    assert(state.cursor === 1);

    state = applyScanCurationKey(state, 'p');
    assert(state.findings[1]?.decision === 'pr-or-skip');
    assert(state.cursor === 2);

    state = applyScanCurationKey(state, 's');
    assert(state.findings[2]?.decision === 'skip');
    assert(
      JSON.stringify(summarizeDecisions(state)) ===
        JSON.stringify({
          undecided: 0,
          'import-as-tracker': 1,
          'pr-or-skip': 1,
          skip: 1,
        })
    );
  });

  test('cycles bucket filters and resets cursor', () => {
    let state = sampleState();
    state = applyScanCurationKey(state, 'f');
    assert(state.bucketFilter === 'new');
    assert(filteredFindings(state).length === 2);

    state = applyScanCurationKey(state, 'f');
    assert(state.bucketFilter === 'hardening');
    assert(filteredFindings(state).length === 1);

    state = applyScanCurationKey(state, 'f');
    assert(state.bucketFilter === 'all');
  });

  test('sets confirmed on Enter', () => {
    let state = sampleState();
    state = applyScanCurationKey(state, 'Enter');
    assert(state.confirmed === true);
  });
});
