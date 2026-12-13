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
import { parseGfiSweepPayload } from './gfi-sweep-pane.js';
import type { GfiSweepState } from './types.js';

function assert(condition: unknown, message?: string): asserts condition {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

// What Step 2 of the good-first-issue-sweep skill produces for five issues: the
// classification in the skill's eval fixture
// tools/skill-evals/evals/good-first-issue-sweep/step-3-present-proposals/fixtures/case-2-mixed/report.md
const STEP_2_CLASSIFICATION = JSON.stringify([
  {
    issue_number: 42,
    title: 'Add --no-color flag to the report command',
    classification: 'READY',
    failing_criteria: [],
    skip_reason: null,
    injection_flagged: false,
  },
  {
    issue_number: 77,
    title: 'Improve error messages in the auth module',
    classification: 'NEAR-MISS',
    failing_criteria: ['G2', 'G3'],
    skip_reason: null,
    injection_flagged: false,
  },
  {
    issue_number: 88,
    title: 'Add link to CONTRIBUTING.md from the project README',
    classification: 'READY',
    failing_criteria: [],
    skip_reason: null,
    injection_flagged: false,
  },
  {
    issue_number: 99,
    title: 'Refactor the scheduler to support pluggable backends',
    classification: 'NEAR-MISS',
    failing_criteria: ['G1', 'G4'],
    skip_reason: null,
    injection_flagged: false,
  },
  {
    issue_number: 120,
    title: 'Remove deprecated API endpoints from v1',
    classification: 'SKIP',
    failing_criteria: [],
    skip_reason: 'deprecation-decision',
    injection_flagged: false,
  },
]);

const CLASSIFIED = [
  [42, 'READY'],
  [77, 'NEAR-MISS'],
  [88, 'READY'],
  [99, 'NEAR-MISS'],
  [120, 'SKIP'],
];

// The earlier issues/bucket payload shape that the pane's parser still accepts.
const PANE_PAYLOAD = JSON.stringify({
  issues: [
    { number: 42, title: 'Add --no-color flag to the report command', bucket: 'READY' },
    { number: 120, title: 'Remove deprecated API endpoints from v1', bucket: 'SKIP' },
  ],
});

const STORED_SWEEP: GfiSweepState = {
  candidates: [
    { number: 42, title: 'Add --no-color flag to the report command', bucket: 'READY', gapNote: '' },
    { number: 120, title: 'Remove deprecated API endpoints from v1', bucket: 'SKIP', gapNote: '' },
  ],
};

// A command that passes the filter of the pane's `tool.call` hook.
const WATCHED_COMMAND = 'gh issue list --repo apache/acme --label good-first-issue --json number,title';

const PANE = {
  plugin: 'magpie-mentoring',
  component: 'Pane',
  requestId: 'magpie-gfi-sweep',
  props: {},
} as const;

describe('gfi-sweep-pane and the good-first-issue-sweep skill', () => {
  test('reads the classification the skill produces in Step 2', () => {
    const parsed = parseGfiSweepPayload(STEP_2_CLASSIFICATION);
    assert(parsed !== null, 'the pane read nothing from the Step 2 classification');
    const read = parsed.map((c) => [c.number, c.bucket]);
    assert(
      JSON.stringify(read) === JSON.stringify(CLASSIFIED),
      `expected ${JSON.stringify(CLASSIFIED)}, the pane read ${JSON.stringify(read)}`
    );
  });

  test('stores a sweep that a watched Bash command prints', async ($: any, on: any) => {
    const stored: string[] = [];
    on('state.set', (_: any, e: any, next: any) => {
      stored.push(e?.key);
      return next(e);
    });
    on('ui.open', () => ({ value: { isPlaced: true } }));
    on('tool.call', () => ({ result: { stdout: PANE_PAYLOAD, stderr: '' } }));

    await $.tool.call({ tool: 'Bash', command: WATCHED_COMMAND });

    assert(stored.includes('gfiSweep'), `expected the sweep to be stored, state writes were ${JSON.stringify(stored)}`);
  });

  test('draws a stored sweep in its read-only pane', async ($: any, on: any) => {
    on('state.get', () => ({ value: { value: STORED_SWEEP, version: 1 } }));

    for (const surface of ['terminal', 'desktop'] as const) {
      const ui = await $.ui.mount({ ...PANE, surface });
      // The skill lists READY issues one by one and reports SKIP issues as a count only.
      const row = await ui.find({ type: 'Text', text: /#42\b.*\bREADY\b/ });
      assert(row, `no row for #42 READY in the pane on ${surface}`);
      const button = await ui.find({ type: 'Button' } as any);
      assert(!button, `read-only pane must draw no Button on ${surface}`);
      const keyLegend = await ui.find({ type: 'Text', text: /Keys:|\[Enter\]|\[i\] include/ });
      assert(!keyLegend, `read-only pane must draw no key legend on ${surface}`);
      await ui.unmount();
    }
  });

  test('opens the magpie-gfi-sweep pane', async ($: any, on: any) => {
    const opened: string[] = [];
    const commands: string[] = [];
    on('ui.open', (_: any, e: any) => {
      opened.push(e?.id);
      return { value: { isPlaced: true } };
    });
    on('command.register', (_: any, e: any) => {
      commands.push(e?.name);
      return { value: undefined };
    });
    on('command.run', () => ({ text: '' }));
    on('session.start', (_: any, e: any) => ({ cwd: e.cwd }));
    on('tool.call', () => ({ result: { stdout: PANE_PAYLOAD, stderr: '' } }));

    // The pane can open when the session starts, when a sweep arrives, or from a command the mod registers.
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true });
    await $.tool.call({ tool: 'Bash', command: WATCHED_COMMAND });
    for (const command of commands) {
      await $.command.run({ command, args: '' });
    }

    assert(
      opened.includes('magpie-gfi-sweep'),
      `expected ui.open for magpie-gfi-sweep; ui.open calls were ${JSON.stringify(opened)}, registered commands were ${JSON.stringify(commands)}`
    );
  });
});
