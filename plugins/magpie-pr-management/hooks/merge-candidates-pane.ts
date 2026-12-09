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

export type MergeBucket = 'ready-to-merge' | 'needs-approval';
export type MergeDecision = 'undecided' | 'approve' | 'skip';

export interface MergeCandidateItem {
  number: number;
  title: string;
  bucket: MergeBucket;
  diffSummary: string;
  decision: MergeDecision;
}

export interface MergeCandidatesState {
  candidates: MergeCandidateItem[];
  cursor: number;
  bucketFilter: 'all' | MergeBucket;
  showDiff: boolean;
  confirmed: boolean;
}

export const INITIAL_MERGE_CANDIDATES_STATE: MergeCandidatesState = {
  candidates: [],
  cursor: 0,
  bucketFilter: 'all',
  showDiff: false,
  confirmed: false,
};

export const mergeCandidatesAtom = atom(
  { plugin: 'magpie-pr-management', key: 'mergeCandidates' },
  INITIAL_MERGE_CANDIDATES_STATE as MergeCandidatesState | null
);

function mapCandidateList(rawList: unknown, bucket: MergeBucket): MergeCandidateItem[] {
  if (!Array.isArray(rawList)) return [];
  const items: MergeCandidateItem[] = [];
  for (const entry of rawList) {
    if (!entry || typeof entry !== 'object') continue;
    const obj = entry as Record<string, unknown>;
    const num = typeof obj.number === 'number' ? obj.number : Number(obj.pr);
    if (!Number.isInteger(num) || num <= 0) continue;
    items.push({
      number: num,
      title: typeof obj.title === 'string' ? obj.title : `PR #${num}`,
      bucket: obj.bucket === 'needs-approval' ? 'needs-approval' : bucket,
      diffSummary:
        typeof obj.diffSummary === 'string'
          ? obj.diffSummary
          : typeof obj.summary === 'string'
            ? obj.summary
            : '',
      decision: 'undecided',
    });
  }
  return items;
}

export function parseQuickMergeScreenPayload(raw: string): MergeCandidateItem[] | null {
  const trimmed = (raw || '').trim();
  if (!trimmed) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== 'object') return null;
  const obj = parsed as Record<string, unknown>;
  const items = [
    ...mapCandidateList(obj.ready ?? obj.ready_to_merge, 'ready-to-merge'),
    ...mapCandidateList(obj.needs_approval ?? obj.needsApproval, 'needs-approval'),
    ...mapCandidateList(obj.candidates, 'ready-to-merge'),
  ];
  return items.length > 0 ? items : null;
}

export function serializeMergeDecisions(state: MergeCandidatesState): string {
  const approve = state.candidates.filter((c) => c.decision === 'approve').map((c) => c.number);
  const skip = state.candidates.filter((c) => c.decision === 'skip').map((c) => c.number);
  return JSON.stringify({ confirmed: state.confirmed, approve, skip }, null, 2) + '\n';
}

export function filteredCandidates(state: MergeCandidatesState): MergeCandidateItem[] {
  if (state.bucketFilter === 'all') {
    return state.candidates;
  }
  return state.candidates.filter((c) => c.bucket === state.bucketFilter);
}

export function applyMergeCandidateKey(
  state: MergeCandidatesState,
  key: string
): MergeCandidatesState {
  const visible = filteredCandidates(state);
  if (visible.length === 0) {
    if (key === 'f') {
      return { ...state, bucketFilter: 'all', cursor: 0, showDiff: false };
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
  if (key === 'v') {
    return { ...state, showDiff: !state.showDiff };
  }

  const decisionByKey: Record<string, MergeDecision> = {
    a: 'approve',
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
    const order: Array<'all' | MergeBucket> = ['all', 'ready-to-merge', 'needs-approval'];
    const nextFilter = order[(order.indexOf(state.bucketFilter) + 1) % order.length] ?? 'all';
    return { ...state, bucketFilter: nextFilter, cursor: 0, showDiff: false };
  }

  if (key === 'Enter') {
    return { ...state, confirmed: true };
  }

  return state;
}

export function summarizeMergeDecisions(
  state: MergeCandidatesState
): Record<MergeDecision, number> {
  const counts: Record<MergeDecision, number> = {
    undecided: 0,
    approve: 0,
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
    const cmd = typeof e?.input?.command === 'string' ? e.input.command : '';
    if (!/\bquick-merge\s+screen\b/.test(cmd)) {
      return res;
    }
    const rawOut =
      typeof res?.stdout === 'string'
        ? res.stdout
        : typeof res?.result?.stdout === 'string'
          ? res.result.stdout
          : '';
    const parsed = parseQuickMergeScreenPayload(rawOut);
    if (parsed) {
      await update($, mergeCandidatesAtom, () => ({
        ...INITIAL_MERGE_CANDIDATES_STATE,
        candidates: parsed,
      }));
      try {
        $.ui.invalidate('ui.render');
      } catch {
        // Safe no-op
      }
    }
    return res;
  });

  on(
    'ui.render',
    { component: 'Pane', id: 'magpie-merge-candidates' },
    async ($: any, e: any, next: any) => {
      const state = (await read($, mergeCandidatesAtom)) as MergeCandidatesState | null;
      if (!state || state.candidates.length === 0) {
        if (typeof next === 'function') return next(e);
        return;
      }

      const visible = filteredCandidates(state);
      const counts = summarizeMergeDecisions(state);
      const clampedCursor = Math.min(Math.max(state.cursor, 0), Math.max(visible.length - 1, 0));
      const selected = visible[clampedCursor];

      try {
        const { Box, Text } = $.ui.resolve(e);
        if (Box && Text) {
          return Box({
            padding: 1,
            children: [
              Text({
                children: [
                  `Merge Candidates (${state.bucketFilter}) — approve:${counts.approve} skip:${counts.skip} undecided:${counts.undecided}`,
                ],
                bold: true,
              }),
              ...visible.slice(0, 15).map((item, idx) =>
                Text({
                  children: [
                    `${idx === clampedCursor ? '>' : ' '} [${item.decision}] #${item.number} (${item.bucket}) ${item.title}`,
                  ],
                })
              ),
              ...(state.showDiff && selected
                ? [Text({ children: [`Diff #${selected.number}: ${selected.diffSummary}`] })]
                : []),
              Text({
                children: [
                  'Keys: [a] approve  [s] skip  [u] undecided  [v] view diff  [f] filter  [Enter] confirm',
                ],
                dimColor: true,
              }),
            ],
          });
        }
      } catch {
        // Fallback cleanly when UI components are unavailable
      }

      if (typeof next === 'function') return next(e);
    }
  );

  on(
    'ui.press',
    { component: 'Pane', id: 'magpie-merge-candidates' },
    async ($: any, e: any, next: any) => {
      const key = typeof e?.key === 'string' ? e.key : '';
      if (!key) {
        if (typeof next === 'function') return next(e);
        return;
      }
      const nextState = (await update($, mergeCandidatesAtom, (prev) =>
        applyMergeCandidateKey((prev as MergeCandidatesState | null) ?? INITIAL_MERGE_CANDIDATES_STATE, key)
      )) as MergeCandidatesState;
      if (key === 'Enter' && nextState.confirmed) {
        try {
          const cwd = await $.session.cwd();
          if (typeof cwd === 'string' && cwd.length > 0) {
            await $.fs.write(`${cwd.replace(/[\\/]+$/, '')}/quick-merge-decisions.json`, serializeMergeDecisions(nextState));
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
    }
  );
}
