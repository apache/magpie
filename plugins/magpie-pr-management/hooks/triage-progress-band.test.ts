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
import type { TriageProgressState } from './types.js';
import {
  computeRemainingCount,
  extractPrNumberFromCommand,
  formatTriageSummary,
  isConfinedProgressPath,
  isTriageFollowup,
  parseTriageProgressPayload,
  processTriageCommand,
  renderTriageProgressBandComponent,
  sanitizePrTitle,
} from './triage-progress-band.js';
import {
  getTriageProgressState,
  handleBashToolCall,
  handleRenderAbovePrompt,
  setTriageProgressState,
} from './review-findings.js';

function must<T>(value: T | null | undefined, what = 'value'): T {
  if (value === null || value === undefined) {
    throw new Error(`missing ${what}`);
  }
  return value;
}

function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

function vettedLabelCommand(pr: number, label = 'ready for maintainer review'): string {
  return (
    '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage ' +
    `pr-add-label ${pr} "${label}"`
  );
}

function assert(condition: any, message?: string): asserts condition {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

function assertStrictEqual(actual: any, expected: any, message?: string): void {
  if (actual !== expected) {
    throw new Error(
      message || `Expected ${JSON.stringify(expected)} but got ${JSON.stringify(actual)}`
    );
  }
}

assert.strictEqual = assertStrictEqual;

function createMockEngine(overrides: any = {}): any {
  const store = new Map<string, any>();
  return {
    state: {
      get: (atom: any) => ({
        isSet: store.has(atom.key),
        value: store.has(atom.key) ? store.get(atom.key) : null,
      }),
      set: (atom: any, wrapped: any) => {
        const prev = store.has(atom.key) ? store.get(atom.key) : null;
        const nextVal =
          typeof wrapped === 'function'
            ? wrapped(prev)
            : wrapped && typeof wrapped === 'object' && 'value' in wrapped
              ? wrapped.value
              : wrapped;
        store.set(atom.key, nextVal);
        return { isSet: true, value: nextVal };
      },
    },
    ui: {
      invalidate: () => {},
      resolve: () => ({
        Box: (p: any) => ({ type: 'Box', ...p }),
        Text: (p: any) => ({ type: 'Text', ...p }),
      }),
    },
    session: {
      cwd: async () => '/workspace/repo',
      root: async () => '/workspace/repo',
    },
    ...overrides,
  };
}

describe('triage-progress-band mod', () => {
  describe('ambient type assignability', () => {
    test('TriageProgressState satisfies PluginState ambient schema', () => {
      const state: TriageProgressState = {
        skill: 'pr-triage',
        total: 10,
        evaluated: 2,
        dispositions: { labeled: 1, nudged: 1, closed: 0, drafted: 0, approved: 0 },
        remaining: 8,
        currentPr: { number: 42, title: 'fix: edge case' },
        processedPrs: [42],
        status: 'running',
        updatedAt: '2026-11-22T00:00:00.000Z',
        renderCount: 0,
      };
      assert.strictEqual(state.skill, 'pr-triage');
      assert.strictEqual(state.processedPrs?.length, 1);
    });
  });

  describe('sanitizePrTitle', () => {
    test('strips ANSI CSI and OSC escape sequences', () => {
      const malicious = '\x1b[31;1mRed Alert\x1b[0m \x1b]50;SetTitle\x07Fix Core';
      const clean = sanitizePrTitle(malicious);
      assert.strictEqual(clean, 'Red Alert Fix Core');
    });

    test('strips Unicode bidirectional overrides, format marks, and paragraph/line separators', () => {
      const spoofed = 'Fix\u202Ereversed\u200B\uFEFF\u061C\u2028line\u2029title';
      const clean = sanitizePrTitle(spoofed);
      assert.strictEqual(clean, 'Fixreversedlinetitle');
    });

    test('strips C0/C1 control characters and HTML/markdown characters', () => {
      const dirty = '`Fix` <script>alert("xss")</script>\x00\x1f\x7f';
      const clean = sanitizePrTitle(dirty);
      assert.strictEqual(clean, 'Fix scriptalert(xss)/script');
    });

    test('truncates strings exceeding maxLen', () => {
      const longTitle = 'A'.repeat(80);
      const clean = sanitizePrTitle(longTitle, 40);
      assert.strictEqual(clean.length, 40);
      assert.strictEqual(clean, 'A'.repeat(40));
    });

    test('returns empty string for non-string or null inputs', () => {
      assert.strictEqual(sanitizePrTitle(null), '');
      assert.strictEqual(sanitizePrTitle(undefined), '');
      assert.strictEqual(sanitizePrTitle(12345), '');
      assert.strictEqual(sanitizePrTitle({}), '');
    });
  });

  describe('computeRemainingCount', () => {
    test('computes remaining PRs accurately', () => {
      assert.strictEqual(computeRemainingCount(24, 8), 16);
      assert.strictEqual(computeRemainingCount(10, 10), 0);
    });

    test('clamps remaining at 0 when evaluated exceeds total', () => {
      assert.strictEqual(computeRemainingCount(10, 15), 0);
    });

    test('handles negative and non-finite values safely', () => {
      assert.strictEqual(computeRemainingCount(-5, 2), 0);
      assert.strictEqual(computeRemainingCount(10, -3), 10);
      assert.strictEqual(computeRemainingCount(NaN, 5), 0);
    });

    test('floors non-integer numbers', () => {
      assert.strictEqual(computeRemainingCount(20.8, 5.2), 15);
    });
  });

  describe('extractPrNumberFromCommand', () => {
    test('extracts PR number when it immediately follows the subcommand', () => {
      assert.strictEqual(extractPrNumberFromCommand('gh pr view 101'), 101);
      assert.strictEqual(extractPrNumberFromCommand('gh pr checkout 202'), 202);
      assert.strictEqual(extractPrNumberFromCommand('gh pr close 303'), 303);
    });

    test('extracts PR number when flags precede the positional argument', () => {
      assert.strictEqual(extractPrNumberFromCommand('gh pr close -c "stale" 404'), 404);
      assert.strictEqual(extractPrNumberFromCommand('gh pr close --comment "not reproducible" 505'), 505);
      assert.strictEqual(extractPrNumberFromCommand('gh pr edit --add-label "area:core" 606'), 606);
      assert.strictEqual(extractPrNumberFromCommand('gh pr comment --body "Please rebase" 707'), 707);
    });

    test('extracts the PR number from a vetted pr-add-label call', () => {
      assert.strictEqual(
        extractPrNumberFromCommand(
          '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-add-label 909 "ready for maintainer review"'
        ),
        909
      );
      assert.strictEqual(
        extractPrNumberFromCommand(
          '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller=pr-management-triage pr-add-label 910 "ready for maintainer review"'
        ),
        910
      );
    });

    test('ignores vetted operations outside label and comment writes', () => {
      assert.strictEqual(
        extractPrNumberFromCommand(
          '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-draft 911'
        ),
        null
      );
    });

    test('extracts quoted PR numbers, quoted URLs, and handles global repo flags', () => {
      assert.strictEqual(extractPrNumberFromCommand('gh pr view "404"'), 404);
      assert.strictEqual(extractPrNumberFromCommand("gh pr view '505'"), 505);
      assert.strictEqual(
        extractPrNumberFromCommand('gh pr view "https://github.com/apache/magpie/pull/606"'),
        606
      );
      assert.strictEqual(
        extractPrNumberFromCommand('gh -R apache/magpie pr view 707'),
        707
      );
      assert.strictEqual(
        extractPrNumberFromCommand('gh --repo apache/magpie pr close 808'),
        808
      );
    });

    test('respects subcommand-specific boolean flags like -c in gh pr view', () => {
      // In gh pr view, -c is --comments (boolean flag, does not take argument)
      assert.strictEqual(extractPrNumberFromCommand('gh pr view -c 909'), 909);
      assert.strictEqual(extractPrNumberFromCommand('gh pr view --comments 1010'), 1010);
      assert.strictEqual(extractPrNumberFromCommand('gh pr view -w 1111'), 1111);
    });

    test('returns null for non-PR commands or missing number', () => {
      assert.strictEqual(extractPrNumberFromCommand('gh issue view 101'), null);
      assert.strictEqual(extractPrNumberFromCommand('gh pr list'), null);
      assert.strictEqual(extractPrNumberFromCommand(''), null);
      assert.strictEqual(extractPrNumberFromCommand(null as any), null);
    });
  });

  describe('parseTriageProgressPayload', () => {
    test('parses a valid JSON payload string', () => {
      const raw = JSON.stringify({
        skill: 'pr-triage',
        total: 20,
        evaluated: 5,
        dispositions: { labeled: 3, nudged: 1, closed: 1, drafted: 0, approved: 0 },
        currentPr: { number: 101, title: 'fix(core): parser bug' },
        processedPrs: [101],
        status: 'running',
      });
      const result = parseTriageProgressPayload(raw);
      assert(result.state);
      assert.strictEqual(result.state.total, 20);
      assert.strictEqual(result.state.evaluated, 5);
      assert.strictEqual(result.state.remaining, 15);
      assert.strictEqual(result.state.dispositions.labeled, 3);
      assert.strictEqual(result.state.currentPr?.number, 101);
      assert.strictEqual(result.state.currentPr?.title, 'fix(core): parser bug');
      assert.strictEqual(result.state.processedPrs?.length, 1);
      assert.strictEqual(result.state.status, 'running');
    });

    test('handles parsed object directly', () => {
      const obj = {
        skill: 'pr-stale-sweep',
        total: 12,
        evaluated: 12,
        dispositions: { labeled: 0, nudged: 8, closed: 4, drafted: 0, approved: 0 },
      };
      const result = parseTriageProgressPayload(obj);
      assert(result.state);
      assert.strictEqual(result.state.skill, 'pr-stale-sweep');
      assert.strictEqual(result.state.total, 12);
      assert.strictEqual(result.state.evaluated, 12);
      assert.strictEqual(result.state.remaining, 0);
      assert.strictEqual(result.state.status, 'completed');
    });

    test('rejects empty or malformed inputs', () => {
      assert.strictEqual(parseTriageProgressPayload('').state, null);
      assert.strictEqual(parseTriageProgressPayload(null).state, null);
      assert.strictEqual(parseTriageProgressPayload('{invalid json').state, null);
      assert.strictEqual(parseTriageProgressPayload(12345).state, null);
    });

    test('sanitizes malicious PR titles within currentPr payload', () => {
      const payload = {
        total: 10,
        evaluated: 1,
        currentPr: { number: 42, title: '\x1b[31mInjected\x1b[0m <script>' },
      };
      const result = parseTriageProgressPayload(payload);
      assert(result.state?.currentPr);
      assert.strictEqual(result.state.currentPr.title, 'Injected script');
    });

    test('enforces defensive bound on processedPrs array length', () => {
      const largeArray = Array.from({ length: 1500 }, (_, i) => i + 1);
      const payload = {
        total: 2000,
        evaluated: 1000,
        processedPrs: largeArray,
      };
      const result = parseTriageProgressPayload(payload);
      assert(result.state?.processedPrs);
      assert.strictEqual(result.state.processedPrs.length, 1000);
    });
  });

  describe('formatTriageSummary', () => {
    test('formats evaluated, active dispositions, and remaining count', () => {
      const state: TriageProgressState = {
        skill: 'pr-triage',
        total: 24,
        evaluated: 8,
        dispositions: { labeled: 4, nudged: 2, closed: 1, drafted: 1, approved: 0 },
        remaining: 16,
        status: 'running',
      };
      const summary = formatTriageSummary(state);
      assert.strictEqual(
        summary,
        '8/24 evaluated \u00B7 4 labeled \u00B7 2 nudged \u00B7 1 closed \u00B7 1 drafted \u00B7 16 remaining'
      );
    });

    test('omits zero-count dispositions cleanly', () => {
      const state: TriageProgressState = {
        skill: 'pr-triage',
        total: 10,
        evaluated: 2,
        dispositions: { labeled: 2, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 8,
        status: 'running',
      };
      const summary = formatTriageSummary(state);
      assert.strictEqual(summary, '2/10 evaluated \u00B7 2 labeled \u00B7 8 remaining');
    });
  });

  describe('renderTriageProgressBandComponent', () => {
    const mockHelpers = {
      Box: (props: any) => ({ type: 'Box', ...props }),
      Text: (props: any) => ({ type: 'Text', ...props }),
    };

    test('returns null if helpers are missing', () => {
      const state: TriageProgressState = {
        skill: 'pr-triage',
        total: 10,
        evaluated: 2,
        dispositions: { labeled: 1, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 8,
        status: 'running',
      };
      assert.strictEqual(renderTriageProgressBandComponent(state, {} as any), null);
    });

    test('renders running band with badge and current PR details', () => {
      const state: TriageProgressState = {
        skill: 'pr-triage',
        total: 20,
        evaluated: 4,
        dispositions: { labeled: 2, nudged: 1, closed: 1, drafted: 0, approved: 0 },
        remaining: 16,
        currentPr: { number: 404, title: 'fix: edge case' },
        status: 'running',
      };
      const rendered = renderTriageProgressBandComponent(state, mockHelpers);
      assert(rendered);
      assert.strictEqual(rendered.type, 'Box');
      assert.strictEqual(rendered.children[0].children[0], '[PR Triage] ');
      assert.strictEqual(rendered.children[0].color, 'cyan');
      assert.strictEqual(rendered.children[2].children[0], ' (current: #404 fix: edge case)');
    });

    test('renders completed band with checkmark when remaining is 0', () => {
      const state: TriageProgressState = {
        skill: 'pr-stale-sweep',
        total: 15,
        evaluated: 15,
        dispositions: { labeled: 5, nudged: 7, closed: 3, drafted: 0, approved: 0 },
        remaining: 0,
        status: 'completed',
      };
      const rendered = renderTriageProgressBandComponent(state, mockHelpers);
      assert(rendered);
      assert.strictEqual(rendered.children[0].children[0], '[PR Stale Sweep] ');
      assert.strictEqual(rendered.children[1].color, 'green');
      assert(rendered.children[1].children[0].includes('Sweep complete: 15/15 evaluated'));
    });
  });

  describe('processTriageCommand', () => {
    test('bootstraps state on gh pr list with limit flag', () => {
      const command = 'gh pr list --state open --limit 25';
      const state = processTriageCommand(command, null);
      assert(state);
      assert.strictEqual(state.total, 25);
      assert.strictEqual(state.evaluated, 0);
      assert.strictEqual(state.remaining, 25);
      assert.strictEqual(state.status, 'running');
    });

    // `/\bvetted-op\b/` would also match `vetted-op-read`: the triage reads must
    // still start a sweep, only the write dispatcher must not.
    test('a vetted-op-read triage read still starts a sweep', () => {
      const command =
        '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller pr-management-triage ' +
        '--save preflight.json gql-pr-triage-preflight';
      const state = processTriageCommand(command, null);
      assert(state);
      assert.strictEqual(state.status, 'running');
    });

    test('the vetted-op write dispatcher never starts a sweep', () => {
      const command =
        '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage ' +
        'pr-add-label 778 "ready for maintainer review"';
      assert.strictEqual(processTriageCommand(command, null), undefined);
    });

    test('supports inline equals syntax for candidate limit flags', () => {
      const state1 = processTriageCommand('gh pr list --limit=35', null);
      assert(state1);
      assert.strictEqual(state1.total, 35);

      const state2 = processTriageCommand('gh pr list -L=50', null);
      assert(state2);
      assert.strictEqual(state2.total, 50);
    });

    test('re-anchors candidate limit when gh pr list is re-run during active sweep', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 10,
        evaluated: 3,
        dispositions: { labeled: 2, nudged: 1, closed: 0, drafted: 0, approved: 0 },
        remaining: 7,
        processedPrs: [101, 102, 103],
        status: 'running',
      };
      const reAnchored = processTriageCommand('gh pr list --limit 20', initial);
      assert(reAnchored);
      assert.strictEqual(reAnchored.total, 20);
      assert.strictEqual(reAnchored.remaining, 17);
    });

    test('preserves monotonic evaluated progress even if processedPrs was omitted', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 10,
        evaluated: 5,
        dispositions: { labeled: 5, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 5,
        processedPrs: [],
        status: 'running',
      };
      const updated = processTriageCommand('gh pr close 999', initial);
      assert(updated);
      assert.strictEqual(updated.evaluated, 6);
      assert.strictEqual(updated.remaining, 4);
    });

    test('updates currentPr on gh pr view command', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 5,
        evaluated: 1,
        dispositions: { labeled: 1, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 4,
        processedPrs: [100],
        status: 'running',
      };
      const updated = processTriageCommand('gh pr view 777 --json title', initial);
      assert(updated);
      assert.strictEqual(updated.currentPr?.number, 777);
    });

    test('increments labeled disposition and evaluates PR once', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 5,
        evaluated: 1,
        dispositions: { labeled: 1, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 4,
        processedPrs: [100],
        status: 'running',
      };
      const updated = processTriageCommand('gh pr edit 777 --add-label "area:core"', initial);
      assert(updated);
      assert.strictEqual(updated.dispositions.labeled, 2);
      assert.strictEqual(updated.evaluated, 2);
      assert.strictEqual(updated.remaining, 3);
      assert(updated.processedPrs?.includes(777));
    });

    test('increments labeled disposition through the vetted pr-add-label', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 5,
        evaluated: 1,
        dispositions: { labeled: 1, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 4,
        processedPrs: [100],
        status: 'running',
      };
      const updated = processTriageCommand(
        '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-add-label 778 "ready for maintainer review"',
        initial
      );
      assert(updated);
      assert.strictEqual(updated.dispositions.labeled, 2);
      assert.strictEqual(updated.evaluated, 2);
      assert.strictEqual(updated.remaining, 3);
      assert(updated.processedPrs?.includes(778));
    });

    test('increments closed disposition through the vetted pr-close', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 5,
        evaluated: 1,
        dispositions: { labeled: 1, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 4,
        processedPrs: [100],
        status: 'running',
      };
      const close = '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage pr-close 779';
      const updated = processTriageCommand(close, initial);
      assert(updated);
      assert.strictEqual(updated.dispositions.closed, 1);
      assert.strictEqual(updated.dispositions.labeled, 1);
      assert.strictEqual(updated.evaluated, 2);
      assert(updated.processedPrs?.includes(779));
      assert.strictEqual(extractPrNumberFromCommand(close), 779);
      assert.strictEqual(isTriageFollowup(close), true);
      assert.strictEqual(processTriageCommand(close.replace('pr-close', '--dry-run pr-close'), initial), undefined);
      // `run-rerun` and other vetted writes are not dispositions.
      assert.strictEqual(processTriageCommand(close.replace('pr-close 779', 'run-rerun 8001'), initial), undefined);
    });

    test('deduplicates multiple actions on the same PR without double-incrementing evaluated', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 5,
        evaluated: 2,
        dispositions: { labeled: 1, nudged: 1, closed: 0, drafted: 0, approved: 0 },
        remaining: 3,
        processedPrs: [100, 777],
        status: 'running',
      };
      // Second operation on already processed PR #777
      const updated = processTriageCommand('gh pr comment --body "Please rebase" 777', initial);
      assert(updated);
      assert.strictEqual(updated.dispositions.nudged, 2);
      assert.strictEqual(updated.evaluated, 2); // Unchanged!
      assert.strictEqual(updated.remaining, 3); // Unchanged!
    });

    // The band counts what happened. A refused label write (the policy exits
    // `5`), or one that failed for any other reason, never moved the PR to
    // done — the retry that succeeds must count it, exactly once.
    const vettedAdd =
      '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage ' +
      'pr-add-label 778 "ready for maintainer review"';

    function sweepInProgress(): TriageProgressState {
      return {
        skill: 'pr-triage',
        total: 5,
        evaluated: 1,
        dispositions: { labeled: 1, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 4,
        processedPrs: [100],
        status: 'running',
      };
    }

    test('counts only a successful vetted comment as a nudge, even with a label-like path', () => {
      const command =
        '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage ' +
        'pr-comment 779 "/workspace/pr-add-label notes.md"';
      assert.strictEqual(extractPrNumberFromCommand(command), 779);
      assert.strictEqual(processTriageCommand(command, null), undefined);
      const preview = command.replace('--caller', '--dry-run --caller');
      assert.strictEqual(processTriageCommand(preview, sweepInProgress()), undefined);
      assert.strictEqual(processTriageCommand(command, sweepInProgress(), { ok: false, exitCode: 3 }), undefined);
      const updated = must(processTriageCommand(command, sweepInProgress(), { ok: true, exitCode: 0 }));
      assert.strictEqual(updated.dispositions.nudged, 1);
      assert.strictEqual(updated.dispositions.labeled, 1);
      assert.strictEqual(updated.evaluated, 2);
      const label = vettedAdd.replace('ready for maintainer review', 'pr-comment');
      assert.strictEqual(must(processTriageCommand(label, updated)).dispositions.nudged, 1);
    });

    test('keeps quoted policy paths together and counts only executed writes', () => {
      const label = vettedAdd.replace('--caller', '--policy-from="/work/other site" --caller');
      const write = label.replace(/pr-add-label .+$/, 'pr-comment 778 /workspace/body.md');
      assert.strictEqual(extractPrNumberFromCommand(label), 778);
      assert.strictEqual(must(processTriageCommand(write, sweepInProgress())).dispositions.nudged, 1);
      assert.strictEqual(must(processTriageCommand(label, sweepInProgress())).dispositions.labeled, 2);
    });

    test('ignores printed commands and invalid PR numbers', () => {
      assert.strictEqual(processTriageCommand('echo ' + vettedAdd, sweepInProgress()), undefined);
      assert.strictEqual(processTriageCommand('uv run echo ' + vettedAdd, sweepInProgress()), undefined);
      assert.strictEqual(extractPrNumberFromCommand('MAGPIE_ALLOW_MENTIONS=1 ' + vettedAdd), 778);
      assert.strictEqual(extractPrNumberFromCommand(vettedAdd.replace('778', '10000000000')), null);
    });

    test('does not count a label write the policy refused (exit 5)', () => {
      const updated = processTriageCommand(vettedAdd, sweepInProgress(), { ok: false, exitCode: 5 });
      assert.strictEqual(updated, undefined);
    });

    test('does not count a label write that failed for any other reason', () => {
      const updated = processTriageCommand(vettedAdd, sweepInProgress(), { ok: false, exitCode: 1 });
      assert.strictEqual(updated, undefined);
    });

    test('counts the retry that succeeds once, after a refusal', () => {
      const before = sweepInProgress();
      assert.strictEqual(
        processTriageCommand(vettedAdd, before, { ok: false, exitCode: 5 }),
        undefined
      );
      const updated = processTriageCommand(vettedAdd, before, { ok: true, exitCode: 0 });
      assert(updated);
      assert.strictEqual(updated.dispositions.labeled, 2);
      assert.strictEqual(updated.evaluated, 2);
      assert.strictEqual(updated.remaining, 3);
      assert.strictEqual(updated.processedPrs?.filter((pr) => pr === 778).length, 1);
    });

    test('does not move the band from a failed gh pr list', () => {
      const updated = processTriageCommand('gh pr list --limit 25', null, { ok: false, exitCode: 1 });
      assert.strictEqual(updated, undefined);
    });

    test('completes sweep when all distinct PRs are evaluated', () => {
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 2,
        evaluated: 1,
        dispositions: { labeled: 1, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 1,
        processedPrs: [100],
        status: 'running',
      };
      const updated = processTriageCommand('gh pr close -c "stale" 101', initial);
      assert(updated);
      assert.strictEqual(updated.dispositions.closed, 1);
      assert.strictEqual(updated.evaluated, 2);
      assert.strictEqual(updated.remaining, 0);
      assert.strictEqual(updated.status, 'completed');
    });
  });

  describe('isConfinedProgressPath', () => {
    test('accepts valid filename residing strictly within workspace cwd', () => {
      assert.strictEqual(
        isConfinedProgressPath('/workspace/repo/.magpie-pr-triage-session123.json', '/workspace/repo'),
        true
      );
    });

    test('rejects sibling directory prefix collision (/workspace/repo-other)', () => {
      assert.strictEqual(
        isConfinedProgressPath('/workspace/repo-other/.magpie-pr-triage-test.json', '/workspace/repo'),
        false
      );
    });

    test('rejects path traversal attempts with ..', () => {
      assert.strictEqual(
        isConfinedProgressPath('/workspace/repo/../../etc/.magpie-pr-triage-test.json', '/workspace/repo'),
        false
      );
    });

    test('fails closed when cwd is null or missing', () => {
      assert.strictEqual(isConfinedProgressPath('/workspace/repo/.magpie-pr-triage-test.json', null), false);
      assert.strictEqual(isConfinedProgressPath('/workspace/repo/.magpie-pr-triage-test.json', undefined), false);
      assert.strictEqual(isConfinedProgressPath('/workspace/repo/.magpie-pr-triage-test.json', ''), false);
    });
  });

  describe('handleRenderAbovePrompt', () => {
    test('passes through to next when triage state is null', async () => {
      const test$ = createMockEngine();

      let nextCalled = false;
      await handleRenderAbovePrompt(test$, { component: 'AbovePrompt' }, () => {
        nextCalled = true;
      });
      assert.strictEqual(nextCalled, true);
    });

    test('renders Box purely without mutating state or triggering invalidations', async () => {
      const test$ = createMockEngine();
      const initial: TriageProgressState = {
        skill: 'pr-triage',
        total: 5,
        evaluated: 5,
        dispositions: { labeled: 3, nudged: 1, closed: 1, drafted: 0, approved: 0 },
        remaining: 0,
        status: 'completed',
      };
      await setTriageProgressState(test$, initial);

      let nextCalled = false;
      const rendered = await handleRenderAbovePrompt(test$, { component: 'AbovePrompt' }, () => {
        nextCalled = true;
      });

      assert(rendered);
      assert.strictEqual(rendered.type, 'Box');
      assert.strictEqual(nextCalled, false); // Consumed by Box render

      // Verify state was NOT mutated during rendering
      const stateAfter = await getTriageProgressState(test$);
      assert(stateAfter);
      assert.strictEqual(stateAfter.status, 'completed');
    });
  });

  describe('handleBashToolCall integration', () => {
    test('updates triage progress state on gh pr commands', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 10,
        evaluated: 0,
        dispositions: { labeled: 0, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 10,
        processedPrs: [],
        status: 'running',
      });

      let nextCalled = false;
      await handleBashToolCall(test$, { command: 'gh pr view 42' }, () => {
        nextCalled = true;
      });

      assert.strictEqual(nextCalled, true);
      const state = await getTriageProgressState(test$);
      assert.strictEqual(state?.currentPr?.number, 42);
    });

    test('counts a label write from the command result, not the command text', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 5,
        evaluated: 0,
        dispositions: { labeled: 0, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 5,
        processedPrs: [],
        status: 'running',
      });
      const command =
        '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage ' +
        'pr-add-label 778 "ready for maintainer review"';

      // The policy refuses the label (exit 5): the write never happened.
      await handleBashToolCall(test$, { command }, () => ({ result: { exitCode: 5, isError: true } }));
      let state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.dispositions.labeled, 0);
      assert.strictEqual(state.evaluated, 0);
      assert.strictEqual(state.processedPrs?.includes(778), false);

      // The retry the maintainer approved goes through, and is counted once.
      await handleBashToolCall(test$, { command }, () => ({ result: { exitCode: 0, isError: false } }));
      state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.dispositions.labeled, 1);
      assert.strictEqual(state.evaluated, 1);
      assert.strictEqual(state.remaining, 4);
      assert.strictEqual(state.processedPrs?.filter((pr) => pr === 778).length, 1);
    });

    test('keeps both counts when two label writes finish out of order', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 5,
        evaluated: 0,
        dispositions: { labeled: 0, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 5,
        processedPrs: [],
        status: 'running',
      });
      const first = deferred<any>();
      const second = deferred<any>();
      // Both start before either finishes, as two parallel Bash calls do.
      const firstCall = handleBashToolCall(
        test$,
        { command: vettedLabelCommand(801) },
        () => first.promise
      );
      const secondCall = handleBashToolCall(
        test$,
        { command: vettedLabelCommand(802) },
        () => second.promise
      );

      // 802 lands first, 801 second: the later one must not overwrite the
      // earlier with the state it read before either write completed.
      second.resolve({ result: { exitCode: 0 } });
      await secondCall;
      first.resolve({ result: { exitCode: 0 } });
      await firstCall;

      const state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.dispositions.labeled, 2);
      assert.strictEqual(state.evaluated, 2);
      assert.strictEqual(state.remaining, 3);
      const processed = (state.processedPrs ?? []).slice().sort((a, b) => a - b);
      assert.strictEqual(JSON.stringify(processed), JSON.stringify([801, 802]));
    });

    test('keeps the accepted count when a refused write finishes after it', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 5,
        evaluated: 0,
        dispositions: { labeled: 0, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 5,
        processedPrs: [],
        status: 'running',
      });
      const accepted = deferred<any>();
      const refused = deferred<any>();
      const acceptedCall = handleBashToolCall(
        test$,
        { command: vettedLabelCommand(802) },
        () => accepted.promise
      );
      const refusedCall = handleBashToolCall(
        test$,
        { command: vettedLabelCommand(803) },
        () => refused.promise
      );

      accepted.resolve({ result: { exitCode: 0 } });
      await acceptedCall;
      // The policy refuses this one (exit 5): it must not undo the accepted write.
      refused.resolve({ result: { exitCode: 5, isError: true } });
      await refusedCall;

      const state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.dispositions.labeled, 1);
      assert.strictEqual(state.evaluated, 1);
      assert.strictEqual(state.remaining, 4);
      assert.strictEqual(JSON.stringify(state.processedPrs), JSON.stringify([802]));
    });

    test('does not count a label write whose tool call threw', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 5,
        evaluated: 0,
        dispositions: { labeled: 0, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 5,
        processedPrs: [],
        status: 'running',
      });

      let threw = false;
      try {
        await handleBashToolCall(
          test$,
          { command: 'gh pr close 901 --repo o/r' },
          () => {
            throw new Error('transport closed');
          }
        );
      } catch {
        threw = true;
      }
      assert.strictEqual(threw, true);
      const state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.dispositions.closed, 0);
      assert.strictEqual(state.evaluated, 0);
    });

    test('a close and then the vetted label of the last PR stay one completed sweep', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 1,
        evaluated: 0,
        dispositions: { labeled: 0, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 1,
        processedPrs: [],
        status: 'running',
      });

      // The last PR is closed first, which completes the sweep...
      await handleBashToolCall(test$, { command: 'gh pr close 42 --repo o/r' }, () => ({
        result: { exitCode: 0 },
      }));
      let state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.status, 'completed');
      assert.strictEqual(state.dispositions.closed, 1);
      assert.strictEqual(state.evaluated, 1);
      assert.strictEqual(state.remaining, 0);

      // ...and labelled through the vetted operation right after. The command
      // carries the caller name `pr-management-triage`; that is an argument, not
      // a new sweep, so the band keeps this sweep and counts the label on it.
      await handleBashToolCall(
        test$,
        { command: vettedLabelCommand(42, 'closed because of multiple quality violations') },
        () => ({ result: { exitCode: 0 } })
      );
      state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.status, 'completed');
      assert.strictEqual(state.dispositions.closed, 1);
      assert.strictEqual(state.dispositions.labeled, 1);
      assert.strictEqual(state.evaluated, 1);
      assert.strictEqual(state.remaining, 0);
      assert.strictEqual(JSON.stringify(state.processedPrs), JSON.stringify([42]));
    });

    test('vetted label removal and comment delivery preserve the last PR and count only the posted note', async () => {
      const test$ = createMockEngine();
      const run = (command: string, exitCode = 0) =>
        handleBashToolCall(test$, { command }, () => ({ result: { exitCode } }));
      const write = '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller pr-management-triage ';
      const remove = write + 'pr-remove-label 42 "ready for maintainer review"';
      const comment = write + 'pr-comment 42 "/workspace/gh pr close.md"';
      await run('gh pr list --limit 1');
      await run(remove);
      assert.strictEqual(must(await getTriageProgressState(test$)).evaluated, 0);
      await run(vettedLabelCommand(42));
      await run(remove, 5);
      await run(remove);
      await run(comment, 3);
      await run(comment + ' --dry-run');
      const before = must(await getTriageProgressState(test$));
      assert.strictEqual(before.status, 'completed');
      assert.strictEqual(before.dispositions.nudged, 0);
      await run(comment);
      const after = must(await getTriageProgressState(test$));
      assert.strictEqual(after.status, 'completed');
      assert.strictEqual(after.evaluated, 1);
      assert.strictEqual(after.dispositions.labeled, 1);
      assert.strictEqual(after.dispositions.nudged, 1);
      assert.strictEqual(after.dispositions.closed, 0);
      await run(write + 'issue-comment 9 "/workspace/pr-add-label.md"');
      assert.strictEqual(await getTriageProgressState(test$), null);
    });

    test('a refused label keeps the completed sweep exactly as it was', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 1,
        evaluated: 0,
        dispositions: { labeled: 0, nudged: 0, closed: 0, drafted: 0, approved: 0 },
        remaining: 1,
        processedPrs: [],
        status: 'running',
      });
      await handleBashToolCall(test$, { command: 'gh pr close 42 --repo o/r' }, () => ({
        result: { exitCode: 0 },
      }));

      // The policy refuses the value (exit 5): nothing was written, so the sweep
      // stays completed with its one close and no label.
      await handleBashToolCall(
        test$,
        { command: vettedLabelCommand(42, 'closed because of multiple quality violations') },
        () => ({ result: { exitCode: 5, isError: true } })
      );
      const state = must(await getTriageProgressState(test$));
      assert.strictEqual(state.status, 'completed');
      assert.strictEqual(state.dispositions.closed, 1);
      assert.strictEqual(state.dispositions.labeled, 0);
      assert.strictEqual(state.evaluated, 1);
    });

    test('clears completed triage state when an unrelated command executes', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 5,
        evaluated: 5,
        dispositions: { labeled: 3, nudged: 1, closed: 1, drafted: 0, approved: 0 },
        remaining: 0,
        status: 'completed',
      });

      let nextCalled = false;
      await handleBashToolCall(test$, { command: 'git commit -m "docs: finish"' }, () => {
        nextCalled = true;
      });

      assert.strictEqual(nextCalled, true);
      const state = await getTriageProgressState(test$);
      assert.strictEqual(state, null);
    });

    test('clears completed triage state and immediately bootstraps new sweep on gh pr list', async () => {
      const test$ = createMockEngine();
      await setTriageProgressState(test$, {
        skill: 'pr-triage',
        total: 5,
        evaluated: 5,
        dispositions: { labeled: 3, nudged: 1, closed: 1, drafted: 0, approved: 0 },
        remaining: 0,
        status: 'completed',
      });

      let nextCalled = false;
      await handleBashToolCall(test$, { command: 'gh pr list --limit 15' }, () => {
        nextCalled = true;
      });

      assert.strictEqual(nextCalled, true);
      const state = await getTriageProgressState(test$);
      assert(state);
      assert.strictEqual(state.status, 'running');
      assert.strictEqual(state.total, 15);
      assert.strictEqual(state.evaluated, 0);
      assert.strictEqual(state.remaining, 15);
    });
  });
});
