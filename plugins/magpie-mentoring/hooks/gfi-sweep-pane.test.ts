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
  INITIAL_GFI_SWEEP_STATE,
  parseGfiSweepPayload,
  register,
  summarizeGfiBuckets,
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
      { number: 11, title: 'Add unit test', bucket: 'READY', gapNote: '' },
      { number: 12, title: 'Clarify docs', bucket: 'NEAR-MISS', gapNote: 'G3' },
      { number: 13, title: 'Large refactor', bucket: 'SKIP', gapNote: 'G1' },
    ],
  };
}

describe('gfi-sweep-pane', () => {
  test('handles empty state safely', () => {
    assert(parseGfiSweepPayload('') === null);
    assert(
      JSON.stringify(summarizeGfiBuckets(INITIAL_GFI_SWEEP_STATE)) ===
        JSON.stringify({ READY: 0, 'NEAR-MISS': 0, SKIP: 0 })
    );
  });

  test('parses the Step 2 classification payload', () => {
    const parsed = parseGfiSweepPayload(
      JSON.stringify({
        schema_version: 1,
        candidates: [
          { issue_number: 11, title: 'Add unit test', classification: 'READY', failing_criteria: [] },
          {
            issue_number: 12,
            title: 'Clarify docs',
            classification: 'NEAR-MISS',
            failing_criteria: ['G3'],
          },
        ],
      })
    );
    assert(parsed !== null && parsed.length === 2);
    assert(parsed[0]?.bucket === 'READY');
    assert(parsed[1]?.bucket === 'NEAR-MISS');
    assert(parsed[1]?.gapNote === 'G3');
  });

  test('summarizes candidate buckets', () => {
    const counts = summarizeGfiBuckets(sampleState());
    assert(
      JSON.stringify(counts) === JSON.stringify({ READY: 1, 'NEAR-MISS': 1, SKIP: 1 })
    );
  });

  test('reads the Step 2 classification and drops entries without one', () => {
    const parsed = parseGfiSweepPayload(
      JSON.stringify({
        schema_version: 1,
        candidates: [
          { issue_number: 7, title: 'Add a flag', classification: 'READY', failing_criteria: [] },
          { issue_number: 8, title: 'No classification' },
          { issue_number: 9, title: 'Unknown classification', classification: 'MAYBE' },
          {
            issue_number: 10,
            title: 'Refactor the scheduler',
            classification: 'NEAR-MISS',
            failing_criteria: ['G2', 'G3'],
          },
        ],
      })
    );
    assert(parsed !== null && parsed.length === 2);
    assert(parsed[0]?.number === 7);
    assert(parsed[0]?.bucket === 'READY');
    assert(parsed[1]?.number === 10);
    assert(parsed[1]?.bucket === 'NEAR-MISS');
    assert(parsed[1]?.gapNote === 'G2, G3');
  });

  test('cleans untrusted titles and gap notes before they are drawn', () => {
    const parsed = parseGfiSweepPayload(
      JSON.stringify({
        candidates: [
          {
            issue_number: 21,
            title: '\x1b[31mFix\x1b[0m the\u202E parser\u200B',
            classification: 'NEAR-MISS',
            failing_criteria: ['G2\x1b]0;x\x07', '\u2066G3'],
          },
          { issue_number: 22, title: 'A'.repeat(201), classification: 'READY' },
          { issue_number: 23, title: '\x1b[0m\u200B', classification: 'SKIP', gapNote: '<b>G1</b>' },
          { issue_number: 24, title: 'B'.repeat(200), classification: 'READY' },
        ],
      })
    );
    assert(parsed !== null && parsed.length === 3, 'an over-long title drops its entry');
    assert(parsed[0]?.title === 'Fix the parser');
    assert(parsed[0]?.gapNote === 'G2, G3');
    assert(parsed[1]?.number === 23 && parsed[1]?.title === '#23', 'an empty cleaned title falls back to the number');
    assert(parsed[1]?.gapNote === 'bG1/b');
    assert(parsed[2]?.title === 'B'.repeat(160));
  });

  test('parses the earlier issues/bucket payload shape', () => {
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
  });

  test('registers no key handler so the pane stays read-only', () => {
    const events: string[] = [];
    register((event: string) => {
      events.push(event);
    });
    assert(events.includes('ui.render'), `expected a render hook, got ${JSON.stringify(events)}`);
    assert(
      !events.includes('ui.press') && !events.includes('ui.key'),
      `read-only pane must not handle keys, got ${JSON.stringify(events)}`
    );
  });

  test('stores the sweep a candidates file write carries', async ($: any, on: any) => {
    const stored: string[] = [];
    const opened: string[] = [];
    on('state.set', (_: any, e: any, next: any) => {
      stored.push(e?.key);
      return next(e);
    });
    on('ui.open', (_: any, e: any) => {
      opened.push(e?.id);
      return { value: { isPlaced: true } };
    });
    on('tool.call', () => ({ result: {} }));

    await $.tool.call({
      tool: 'Write',
      file_path: '/repo/.magpie-mentoring-gfi-candidates.json',
      content: JSON.stringify({
        schema_version: 1,
        candidates: [{ issue_number: 42, title: 'Add a flag', classification: 'READY' }],
      }),
    });

    assert(stored.includes('gfiSweep'), `expected the sweep to be stored, got ${JSON.stringify(stored)}`);
    assert(opened.includes('magpie-gfi-sweep'), `expected the pane to open, got ${JSON.stringify(opened)}`);
  });
});
