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

export type ScanDecision = 'undecided' | 'import-as-tracker' | 'pr-or-skip' | 'skip';

export interface ScanFindingItem {
  id: string;
  title: string;
  severity: string;
  bucket: string;
  decision: ScanDecision;
}

export interface ScanCurationState {
  findings: ScanFindingItem[];
  cursor: number;
  bucketFilter: string;
  confirmed: boolean;
}

export const INITIAL_SCAN_CURATION_STATE: ScanCurationState = {
  findings: [],
  cursor: 0,
  bucketFilter: 'all',
  confirmed: false,
};

export function filteredFindings(state: ScanCurationState): ScanFindingItem[] {
  if (state.bucketFilter === 'all') {
    return state.findings;
  }
  return state.findings.filter((f) => f.bucket === state.bucketFilter);
}

export function applyScanCurationKey(state: ScanCurationState, key: string): ScanCurationState {
  const visible = filteredFindings(state);
  if (visible.length === 0) {
    if (key === 'f') {
      return { ...state, bucketFilter: 'all', cursor: 0 };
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

  const decisionByKey: Record<string, ScanDecision> = {
    i: 'import-as-tracker',
    p: 'pr-or-skip',
    s: 'skip',
    u: 'undecided',
  };
  if (key in decisionByKey) {
    const nextDecision = decisionByKey[key];
    const nextFindings = state.findings.map((f) =>
      f.id === current.id ? { ...f, decision: nextDecision } : f
    );
    return {
      ...state,
      findings: nextFindings,
      cursor: Math.min(clampedCursor + 1, visible.length - 1),
      confirmed: false,
    };
  }

  if (key === 'f') {
    const buckets = ['all', ...Array.from(new Set(state.findings.map((f) => f.bucket)))];
    const idx = buckets.indexOf(state.bucketFilter);
    const nextBucket = buckets[(idx + 1) % buckets.length];
    return { ...state, bucketFilter: nextBucket, cursor: 0 };
  }

  if (key === 'Enter') {
    return { ...state, confirmed: true };
  }

  return state;
}

export function summarizeDecisions(state: ScanCurationState): Record<ScanDecision, number> {
  const counts: Record<ScanDecision, number> = {
    undecided: 0,
    'import-as-tracker': 0,
    'pr-or-skip': 0,
    skip: 0,
  };
  for (const item of state.findings) {
    counts[item.decision] += 1;
  }
  return counts;
}

export function register(on: any): void {
  on('ui.render', { component: 'Pane', id: 'magpie-scan-curation' }, async ($: any, e: any, next: any) => {
    const { atom, read } = await import('claude-code');
    const scanCurationAtom = atom<ScanCurationState>(
      { plugin: 'magpie-security', key: 'scanCuration' },
      INITIAL_SCAN_CURATION_STATE
    );
    const state = await read($, scanCurationAtom);
    if (!state || state.findings.length === 0) {
      if (typeof next === 'function') return next(e);
      return;
    }

    const visible = filteredFindings(state);
    const counts = summarizeDecisions(state);
    try {
      const { Box, Text } = $.ui.resolve(e);
      if (Box && Text) {
        return Box({
          padding: 1,
          children: [
            Text({
              children: [
                `Scan Curation (${state.bucketFilter}) — import:${counts['import-as-tracker']} pr:${counts['pr-or-skip']} skip:${counts.skip} undecided:${counts.undecided}`,
              ],
              bold: true,
            }),
            ...visible.slice(0, 15).map((item, idx) =>
              Text({
                children: [
                  `${idx === state.cursor ? '>' : ' '} [${item.decision}] ${item.id} (${item.severity}) ${item.title}`,
                ],
              })
            ),
            Text({
              children: ['Keys: [i]mport  [p]r-or-skip  [s]kip  [u]ndecided  [f]ilter  [Enter] confirm'],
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

  on('ui.press', { component: 'Pane', id: 'magpie-scan-curation' }, async ($: any, e: any, next: any) => {
    const key = typeof e?.key === 'string' ? e.key : '';
    if (!key) {
      if (typeof next === 'function') return next(e);
      return;
    }
    const { atom, update } = await import('claude-code');
    const scanCurationAtom = atom<ScanCurationState>(
      { plugin: 'magpie-security', key: 'scanCuration' },
      INITIAL_SCAN_CURATION_STATE
    );
    await update($, scanCurationAtom, (prev) => applyScanCurationKey(prev, key));
    try {
      $.ui.invalidate('ui.render');
    } catch {
      // Safe no-op
    }
  });
}
