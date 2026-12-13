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

import { atom, read, update } from 'claude-code';
import type { GfiBucket, GfiCandidateItem, GfiDecision, GfiSweepState } from './types.js';

export const INITIAL_GFI_SWEEP_STATE: GfiSweepState = {
  candidates: [],
  cursor: 0,
  bucketFilter: 'all',
  confirmed: false,
};

export const gfiSweepAtom = atom(
  { plugin: 'magpie-mentoring', key: 'gfiSweep' },
  INITIAL_GFI_SWEEP_STATE as GfiSweepState | null
);

export const PANE_ID = 'magpie-gfi-sweep';
export const GFI_CANDIDATE_FILE = /^\.magpie-mentoring-gfi-candidates\.json$/;
export const GFI_DECISION_FILE = '.magpie-mentoring-gfi-decisions.json';

function normalizeBucket(raw: unknown): GfiBucket | null {
  if (raw === 'READY' || raw === 'NEAR-MISS' || raw === 'SKIP') {
    return raw;
  }
  return null;
}

function candidateNumber(raw: unknown): number | null {
  if (typeof raw !== 'number' && typeof raw !== 'string') return null;
  const num = Number(raw);
  return Number.isInteger(num) && num > 0 ? num : null;
}

function candidateGapNote(entry: Record<string, unknown>): string {
  if (Array.isArray(entry.failing_criteria)) {
    return entry.failing_criteria.filter((code): code is string => typeof code === 'string').join(', ');
  }
  return typeof entry.gapNote === 'string' ? entry.gapNote : '';
}

export function parseGfiSweepPayload(raw: string): GfiCandidateItem[] | null {
  const trimmed = (raw || '').trim();
  if (!trimmed) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return null;
  }
  const envelope = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null;
  const rawList = Array.isArray(parsed)
    ? parsed
    : Array.isArray(envelope?.candidates)
      ? (envelope?.candidates as unknown[])
      : Array.isArray(envelope?.issues)
        ? (envelope?.issues as unknown[])
        : null;
  if (!rawList) return null;

  const items: GfiCandidateItem[] = [];
  for (const entry of rawList) {
    if (!entry || typeof entry !== 'object') continue;
    const obj = entry as Record<string, unknown>;
    const num = candidateNumber(obj.issue_number ?? obj.number ?? obj.issue);
    if (num === null) continue;
    const bucket = normalizeBucket(obj.classification ?? obj.bucket);
    if (bucket === null) continue;
    items.push({
      number: num,
      title: typeof obj.title === 'string' ? obj.title : `#${num}`,
      bucket,
      gapNote: candidateGapNote(obj),
      decision: 'undecided',
    });
  }
  return items.length > 0 ? items : null;
}

async function hydrateGfiSweep($: any, items: GfiCandidateItem[]): Promise<void> {
  await update($, gfiSweepAtom, () => ({
    ...INITIAL_GFI_SWEEP_STATE,
    candidates: items,
  }));
  try {
    $.ui.invalidate('ui.render');
  } catch {
    // Safe no-op
  }
  try {
    await $.ui.open({ id: PANE_ID, title: 'GFI Sweep' });
  } catch {
    // Fail-open when the harness cannot place the pane
  }
}

function firstString(...values: unknown[]): string {
  const found = values.find((value) => typeof value === 'string');
  return typeof found === 'string' ? found : '';
}

function isGfiSweepPane(e: any): boolean {
  if (e?.requestId && e.requestId !== PANE_ID) return false;
  if (e?.id && e.id !== PANE_ID) return false;
  return true;
}

export function serializeGfiDecisions(state: GfiSweepState): string {
  const include = state.candidates.filter((c) => c.decision === 'include').map((c) => c.number);
  const skip = state.candidates.filter((c) => c.decision === 'skip').map((c) => c.number);
  return JSON.stringify({ confirmed: state.confirmed, include, skip }, null, 2) + '\n';
}

export function filteredGfiCandidates(state: GfiSweepState): GfiCandidateItem[] {
  if (state.bucketFilter === 'all') {
    return state.candidates;
  }
  return state.candidates.filter((c) => c.bucket === state.bucketFilter);
}

export function applyGfiSweepKey(state: GfiSweepState, key: string): GfiSweepState {
  const visible = filteredGfiCandidates(state);
  if (visible.length === 0) {
    if (key === 'f') {
      return { ...state, bucketFilter: 'all', cursor: 0 };
    }
    return state;
  }

  const clampedCursor = Math.min(Math.max(state.cursor, 0), visible.length - 1);
  const current = visible[clampedCursor];
  if (!current) {
    return state;
  }

  if (key === 'j' || key === 'ArrowDown') {
    return { ...state, cursor: Math.min(clampedCursor + 1, visible.length - 1) };
  }
  if (key === 'k' || key === 'ArrowUp') {
    return { ...state, cursor: Math.max(clampedCursor - 1, 0) };
  }

  const decisionByKey: Record<string, GfiDecision> = {
    i: 'include',
    s: 'skip',
    u: 'undecided',
  };
  const nextDecision = decisionByKey[key];
  if (nextDecision !== undefined) {
    return {
      ...state,
      candidates: state.candidates.map((c) =>
        c.number === current.number ? { ...c, decision: nextDecision } : c
      ),
      cursor: Math.min(clampedCursor + 1, visible.length - 1),
      confirmed: false,
    };
  }

  if (key === 'f') {
    const order: Array<'all' | GfiBucket> = ['all', 'READY', 'NEAR-MISS', 'SKIP'];
    const nextFilter = order[(order.indexOf(state.bucketFilter) + 1) % order.length] ?? 'all';
    return { ...state, bucketFilter: nextFilter, cursor: 0 };
  }

  if (key === 'Enter') {
    return { ...state, confirmed: true };
  }

  return state;
}

export function summarizeGfiDecisions(state: GfiSweepState): Record<GfiDecision, number> {
  const counts: Record<GfiDecision, number> = {
    undecided: 0,
    include: 0,
    skip: 0,
  };
  for (const item of state.candidates) {
    counts[item.decision] += 1;
  }
  return counts;
}

export function register(on: any): void {
  on('tool.call', { tool: 'Bash' }, async ($: any, e: any, next: any) => {
    const res = typeof next === 'function' ? await next(e) : e;
    const cmd = firstString(e?.command, e?.input?.command);
    if (!/\b(good-first-issue|gfi)\b/.test(cmd)) {
      return res;
    }
    const rawOut =
      typeof res?.stdout === 'string'
        ? res.stdout
        : typeof res?.result?.stdout === 'string'
          ? res.result.stdout
          : '';
    const parsed = parseGfiSweepPayload(rawOut);
    if (parsed) {
      await hydrateGfiSweep($, parsed);
    }
    return res;
  });

  on('tool.call', { tool: 'Write' }, async ($: any, e: any, next: any) => {
    const res = typeof next === 'function' ? await next(e) : e;
    const path = firstString(e?.file_path, e?.path, e?.filePath);
    const name = path.replace(/\\/g, '/').split('/').pop() ?? '';
    if (!GFI_CANDIDATE_FILE.test(name)) {
      return res;
    }
    const parsed = parseGfiSweepPayload(typeof e?.content === 'string' ? e.content : '');
    if (parsed) {
      await hydrateGfiSweep($, parsed);
    }
    return res;
  });

  on('ui.render', { component: 'Pane' }, async ($: any, e: any, next: any) => {
    if (!isGfiSweepPane(e)) {
      return typeof next === 'function' ? next(e) : undefined;
    }
    const state = (await read($, gfiSweepAtom)) as GfiSweepState | null;
    if (!state || state.candidates.length === 0) {
      if (typeof next === 'function') return next(e);
      return;
    }

    const visible = filteredGfiCandidates(state);
    const counts = summarizeGfiDecisions(state);
    const clampedCursor = Math.min(Math.max(state.cursor, 0), Math.max(visible.length - 1, 0));

    try {
      const { Box, Text } = $.ui.resolve(e);
      if (Box && Text) {
        return Box({
          padding: 1,
          children: [
            Text({
              children: [
                `GFI Sweep (${state.bucketFilter}) — include:${counts.include} skip:${counts.skip} undecided:${counts.undecided}`,
              ],
              bold: true,
            }),
            ...visible.slice(0, 15).map((item, idx) =>
              Text({
                children: [
                  `${idx === clampedCursor ? '>' : ' '} [${item.decision}] #${item.number} (${item.bucket}) ${item.title}${item.gapNote ? ` [${item.gapNote}]` : ''}`,
                ],
              })
            ),
            Text({
              children: ['Keys: [i] include  [s] skip  [u] undecided  [f] filter  [Enter] confirm'],
              dimColor: true,
            }),
          ],
        });
      }
    } catch {
      // Fallback cleanly when UI components are unavailable
    }

    if (typeof next === 'function') return next(e);
  });

  on('ui.press', { component: 'Pane' }, async ($: any, e: any, next: any) => {
    if (!isGfiSweepPane(e)) {
      return typeof next === 'function' ? next(e) : undefined;
    }
    const key = typeof e?.key === 'string' ? e.key : '';
    if (!key) {
      if (typeof next === 'function') return next(e);
      return;
    }
    const nextState = (await update($, gfiSweepAtom, (prev) =>
      applyGfiSweepKey((prev as GfiSweepState | null) ?? INITIAL_GFI_SWEEP_STATE, key)
    )) as GfiSweepState;
    if (key === 'Enter' && nextState.confirmed) {
      try {
        const cwd = await $.session.cwd();
        if (typeof cwd === 'string' && cwd.length > 0) {
          await $.fs.write(
            `${cwd.replace(/[\\/]+$/, '')}/${GFI_DECISION_FILE}`,
            serializeGfiDecisions(nextState)
          );
        }
      } catch {
        // Best-effort local decision staging
      }
    }
    try {
      $.ui.invalidate('ui.render');
    } catch {
      // Safe no-op
    }
  });
}

export default register;
