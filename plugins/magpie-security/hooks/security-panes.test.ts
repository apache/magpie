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
import { getImportMdState, setImportMdState } from './import-md-progress-band.js';
import { handleImportMdBashToolCall, register } from './security-panes.js';

function assertOk(cond: unknown, msg?: string): asserts cond {
  if (!cond) {
    throw new Error(msg ?? 'assertOk failed');
  }
}

const ROLLUP =
  'vetted-op-tracker --caller issue-import-from-md rollup-append 42 "Import from markdown (audit, finding 1/3)" body.md';

describe('security-panes', () => {
  test('register wires the band and both panes', () => {
    const seen: string[] = [];
    register((event: string, opts: any) => {
      seen.push(`${event}:${opts?.tool ?? opts?.component ?? opts?.command ?? ''}`);
    });
    assertOk(seen.includes('tool.call:Bash'), 'the band observes Bash calls');
    assertOk(seen.includes('ui.render:AbovePrompt'), 'the band renders above the prompt');
    assertOk(seen.includes('ui.render:Pane'), 'the panes render');
    assertOk(seen.includes('session.start:'), 'the triage queue pane starts with the session');
  });

  test('a rollup-append command advances the band and the call goes on', () => {
    setImportMdState(null);
    let invalidated = false;
    let passed: unknown;
    const $ = { ui: { invalidate: () => (invalidated = true) } };
    handleImportMdBashToolCall($, { command: ROLLUP }, (e: unknown) => (passed = e));
    const state = getImportMdState();
    assertOk(state && state.completed === 1 && state.total === 3, 'the band counts the finding');
    assertOk(invalidated, 'the band is redrawn');
    assertOk((passed as any)?.command === ROLLUP, 'the call is passed on unchanged');
    setImportMdState(null);
  });

  test('any other command leaves the band alone and never blocks', () => {
    setImportMdState(null);
    let passed = false;
    const result = handleImportMdBashToolCall({}, { command: 'git commit -m "Fix CVE-2026-1234"' }, () => {
      passed = true;
    });
    assertOk(passed && result === undefined, 'the call is passed on');
    assertOk(getImportMdState() === null, 'no band appears');
  });
});
