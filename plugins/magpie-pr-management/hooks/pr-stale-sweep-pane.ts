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

export type StalePrDisposition = 'draft' | 'close' | 'skip';

export interface StalePrItem {
  number: number;
  title: string;
  author: string;
  daysInactive: number;
  disposition: StalePrDisposition;
}

export interface StalePrSweepState {
  items: StalePrItem[];
  cursor: number;
  submitted: boolean;
}

export interface StalePrActionPayload {
  version: 1;
  decisions: Array<{
    number: number;
    disposition: StalePrDisposition;
  }>;
}

export const STALE_PR_QUEUE_FILENAME = '.magpie-pr-stale-sweep-queue.json';
export const STALE_PR_ACTION_FILENAME = '.magpie-pr-stale-sweep-action.json';
export const MAX_STALE_PRS = 100;

let activeStalePrState: StalePrSweepState | null = null;

/**
 * Returns the active in-memory `pr-stale-sweep` state.
 */
export function getStalePrSweepState(): StalePrSweepState | null {
  return activeStalePrState;
}

/**
 * Sets the active in-memory `pr-stale-sweep` state.
 */
export function setStalePrSweepState(next: StalePrSweepState | null): void {
  activeStalePrState = next;
}

/**
 * Strips ANSI escapes, Unicode BiDi overrides, zero-width characters, and C0/C1 controls.
 */
export function sanitizeStalePrText(raw: unknown, maxLen: number = 80): string {
  if (typeof raw !== 'string') return '';
  return raw
    .replace(/\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g, '')
    .replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '')
    .replace(/\x1b[@-Z\\-_]/g, '')
    .replace(/[\u202A-\u202E\u2066-\u2069\u200E\u200F\u061C\u2028\u2029]/g, '')
    .replace(/[\u200B-\u200D\uFEFF\u2060\u00AD\uFE00-\uFE0F]/g, '')
    .replace(/[\r\n\t]+/g, ' ')
    .replace(/[\x00-\x1f\x7f-\x9f]/g, '')
    .replace(/ {2,}/g, ' ')
    .trim()
    .slice(0, maxLen);
}

function isStalePrDisposition(raw: unknown): raw is StalePrDisposition {
  return raw === 'draft' || raw === 'close' || raw === 'skip';
}

/**
 * Parses and sanitizes `.magpie-pr-stale-sweep-queue.json` into `StalePrSweepState`.
 */
export function parseStalePrQueue(raw: unknown): StalePrSweepState | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as { items?: unknown };
  if (!Array.isArray(obj.items)) return null;

  const items: StalePrItem[] = [];
  for (const entry of obj.items.slice(0, MAX_STALE_PRS)) {
    if (!entry || typeof entry !== 'object') continue;
    const item = entry as Record<string, unknown>;
    const num = typeof item.number === 'number' && Number.isInteger(item.number) && item.number > 0
      ? item.number
      : null;
    if (num === null) continue;
    const title = sanitizeStalePrText(item.title, 72) || '(untitled)';
    const author = sanitizeStalePrText(item.author, 39) || 'unknown';
    const daysInactive =
      typeof item.daysInactive === 'number' && Number.isFinite(item.daysInactive)
        ? Math.max(0, Math.floor(item.daysInactive))
        : 0;
    const disposition: StalePrDisposition = isStalePrDisposition(item.disposition)
      ? item.disposition
      : 'skip';
    items.push({ number: num, title, author, daysInactive, disposition });
  }

  return { items, cursor: 0, submitted: false };
}

/**
 * Moves the cursor by `delta`, clamped to `[0, items.length - 1]`.
 */
export function moveStalePrCursor(state: StalePrSweepState, delta: number): StalePrSweepState {
  if (state.items.length === 0) return { ...state, cursor: 0 };
  const next = Math.max(0, Math.min(state.items.length - 1, state.cursor + delta));
  return { ...state, cursor: next };
}

/**
 * Updates the disposition on the focused PR row.
 */
export function setStalePrDisposition(
  state: StalePrSweepState,
  disposition: StalePrDisposition
): StalePrSweepState {
  if (state.items.length === 0) return state;
  const items = state.items.map((item, idx) =>
    idx === state.cursor ? { ...item, disposition } : item
  );
  return { ...state, items };
}

/**
 * Builds the staged action payload from the current state.
 */
export function buildStalePrAction(state: StalePrSweepState): StalePrActionPayload {
  return {
    version: 1,
    decisions: state.items.map((item) => ({
      number: item.number,
      disposition: item.disposition,
    })),
  };
}

/**
 * Renders the stale-PR curation `Pane` lines.
 */
export function renderStalePrLines(state: StalePrSweepState): string[] {
  const lines: string[] = [
    `Stale PR Sweep (${state.items.length} PRs)`,
    '  PR      Inactive  Disposition  Title',
    '  ─────────────────────────────────────────────────────────────────────',
  ];
  state.items.forEach((item, idx) => {
    const pointer = idx === state.cursor ? '>' : ' ';
    const pr = `#${item.number}`.padEnd(6).slice(0, 6);
    const days = `${item.daysInactive}d`.padEnd(8).slice(0, 8);
    const disp = item.disposition.padEnd(11).slice(0, 11);
    lines.push(`${pointer} ${pr}  ${days}  ${disp}  ${item.title}`);
  });
  lines.push('');
  lines.push('[↑/↓] move  [d] draft  [c] close  [s] skip  [Enter] stage  [q] close');
  return lines;
}
