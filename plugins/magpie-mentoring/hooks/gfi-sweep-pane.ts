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
import { sanitizeIssueTitle } from './sanitize-text.js';
import type { GfiBucket, GfiCandidateItem, GfiSweepState } from './types.js';

export const INITIAL_GFI_SWEEP_STATE: GfiSweepState = {
  candidates: [],
};

export const gfiSweepAtom = atom(
  { plugin: 'magpie-mentoring', key: 'gfiSweep' },
  INITIAL_GFI_SWEEP_STATE as GfiSweepState | null
);

export const PANE_ID = 'magpie-gfi-sweep';
export const GFI_CANDIDATE_FILE = /^\.magpie-mentoring-gfi-candidates\.json$/;
// Issue titles and gap notes are untrusted: cleaned before the pane draws them,
// with the limits the magpie-issue stale-sweep pane uses.
export const MAX_TITLE_INPUT = 200;
export const MAX_TITLE_SHOWN = 160;
export const MAX_GAP_NOTE_SHOWN = 80;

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
    const codes = entry.failing_criteria
      .map((code) => sanitizeIssueTitle(code, MAX_GAP_NOTE_SHOWN))
      .filter((code) => code.length > 0);
    return codes.join(', ').slice(0, MAX_GAP_NOTE_SHOWN);
  }
  return sanitizeIssueTitle(entry.gapNote, MAX_GAP_NOTE_SHOWN);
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
    if (typeof obj.title === 'string' && obj.title.length > MAX_TITLE_INPUT) continue;
    const title = sanitizeIssueTitle(obj.title, MAX_TITLE_SHOWN);
    items.push({
      number: num,
      title: title || `#${num}`,
      bucket,
      gapNote: candidateGapNote(obj),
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

export function summarizeGfiBuckets(state: GfiSweepState): Record<GfiBucket, number> {
  const counts: Record<GfiBucket, number> = {
    READY: 0,
    'NEAR-MISS': 0,
    SKIP: 0,
  };
  for (const item of state.candidates) {
    counts[item.bucket] += 1;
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

    const counts = summarizeGfiBuckets(state);

    try {
      const { Box, Text } = $.ui.resolve(e);
      if (Box && Text) {
        return Box({
          padding: 1,
          children: [
            Text({
              children: [
                `GFI Sweep - READY:${counts.READY} NEAR-MISS:${counts['NEAR-MISS']} SKIP:${counts.SKIP}`,
              ],
              bold: true,
            }),
            ...state.candidates.slice(0, 30).map((item) =>
              Text({
                children: [
                  ` #${item.number} (${item.bucket}) ${item.title}${item.gapNote ? ` [${item.gapNote}]` : ''}`,
                ],
              })
            ),
            Text({
              children: ['Review only; confirm or decline labels in the chat.'],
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
}

export default register;
