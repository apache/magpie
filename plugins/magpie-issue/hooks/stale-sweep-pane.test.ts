// SPDX-License-Identifier: Apache-2.0
//
// Licensed to the Apache Software Foundation (ASF) under one
// or more contributor license agreements. See the NOTICE file
// distributed with this work for additional information.

import { describe, test } from 'claude-code/testing';
import {
  chooseStaleSweepDecision,
  getStaleSweepPaneState,
  parseStaleSweepCandidates,
  renderStaleSweepPane,
  setStaleSweepPaneState,
} from './stale-sweep-pane.js';

function assert(condition: any, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

function engine(): any {
  const values = new Map<string, any>();
  return {
    state: {
      get: (a: any) => ({ isSet: values.has(a.key), value: values.get(a.key) ?? null }),
      set: (a: any, value: any) => { const next = typeof value === 'function' ? value(values.get(a.key) ?? null) : value; values.set(a.key, next); return { value: next }; },
    },
    fs: { write: async (_path: string, _content: string) => {} },
    session: { cwd: async () => '/workspace/repo', root: async () => '/workspace/repo' },
    ui: { invalidate: () => {}, resolve: () => ({ Box: (p: any) => ({ type: 'Box', ...p }), Text: (p: any) => ({ type: 'Text', ...p }), Button: (p: any) => ({ type: 'Button', ...p }) }) },
  };
}

describe('stale-sweep-pane mod', () => {
  test('parses only bounded actionable candidates', () => {
    const parsed = parseStaleSweepCandidates(JSON.stringify({ schema_version: 1, candidates: [
      { issue_number: 12, title: 'Old issue', disposition: 'REQUEST-UPDATE', days_idle: 95 },
      { issue_number: 0, title: 'Invalid', disposition: 'CLOSE-STALE', days_idle: 10 },
    ] }));
    assert(parsed !== null, 'expected candidate payload');
    assert(parsed.candidates.length === 1, 'invalid candidates must be discarded');
    assert(parsed.candidates[0]?.issue_number === 12, 'wrong candidate retained');
    assert(/^[0-9a-f]{64}$/.test(parsed.candidatesSha256 ?? ''), 'candidates digest was not recorded');
  });

  test('pane renders all three safe curation actions', async () => {
    const test$ = engine();
    await setStaleSweepPaneState(test$, {
      schema_version: 1,
      sourcePath: '/workspace/repo/.magpie-issue-stale-candidates.json',
      candidates: [{ issue_number: 12, title: 'Old issue', disposition: 'REQUEST-UPDATE', days_idle: 95 }],
      decisions: {},
    });
    const buttons: any[] = [];
    const pane = renderStaleSweepPane({ ...test$, ui: { ...test$.ui, resolve: () => ({ Box: (p: any) => ({ type: 'Box', ...p }), Text: (p: any) => ({ type: 'Text', ...p }), Button: (p: any) => { buttons.push(p); return p; } }) } }, {}, await getStaleSweepPaneState(test$));
    assert(pane !== null, 'expected pane');
    assert(buttons.map((button) => button.key).join(',') === 'stale-nudge-12,stale-close-12,stale-skip-12', 'expected safe action buttons');
  });

  test('button decision is staged without invoking tracker commands', async () => {
    const writes: string[] = [];
    const test$ = engine();
    test$.fs.stat = async () => { const err: any = new Error('ENOENT'); err.code = 'ENOENT'; throw err; };
    test$.fs.write = async (_path: string, content: string) => writes.push(content);
    await setStaleSweepPaneState(test$, {
      schema_version: 1,
      sourcePath: '/workspace/repo/.magpie-issue-stale-candidates.json',
      candidates: [{ issue_number: 12, title: 'Old issue', disposition: 'CLOSE-STALE', days_idle: 190 }],
      decisions: {},
    });
    await chooseStaleSweepDecision(test$, 12, 'CLOSE-STALE');
    const current = await getStaleSweepPaneState(test$);
    assert(current?.decisions[12] === 'CLOSE-STALE', 'decision was not stored');
    assert(writes.length === 1 && writes[0]?.includes('CLOSE-STALE'), 'decision file was not staged');
    assert(JSON.parse(writes[0] ?? '{}').source_candidates_sha256 === null, 'state without a digest must record null');
  });
});
