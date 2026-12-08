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
  if (key in decisionByKey) {
    const nextDecision = decisionByKey[key];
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
    const nextFilter = order[(order.indexOf(state.bucketFilter) + 1) % order.length];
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
  on(
    'ui.render',
    { component: 'Pane', id: 'magpie-merge-candidates' },
    async ($: any, e: any, next: any) => {
      const { atom, read } = await import('claude-code');
      const mergeCandidatesAtom = atom<MergeCandidatesState>(
        { plugin: 'magpie-pr-management', key: 'mergeCandidates' },
        INITIAL_MERGE_CANDIDATES_STATE
      );
      const state = await read($, mergeCandidatesAtom);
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
                  'Keys: [a]pprove  [s]kip  [u]ndecided  [v]iew diff  [f]ilter  [Enter] confirm',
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
      const { atom, update } = await import('claude-code');
      const mergeCandidatesAtom = atom<MergeCandidatesState>(
        { plugin: 'magpie-pr-management', key: 'mergeCandidates' },
        INITIAL_MERGE_CANDIDATES_STATE
      );
      await update($, mergeCandidatesAtom, (prev) => applyMergeCandidateKey(prev, key));
      try {
        $.ui.invalidate('ui.render');
      } catch {
        // Safe no-op
      }
    }
  );
}
