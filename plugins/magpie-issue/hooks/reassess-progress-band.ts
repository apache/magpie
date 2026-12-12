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

export interface ReassessProgressState {
  campaignId: string;
  completed: number;
  lastKey: string;
  lastClassification: string;
  counts: Record<string, number>;
  done: boolean;
}

const VERDICT_PATH_RE = /\/([A-Za-z0-9._-]+)\/([A-Za-z0-9._-]+)\/verdict\.json$/;
const SUMMARY_PATH_RE = /\/([A-Za-z0-9._-]+)\/summary\.(?:json|md)$/;

let activeReassessState: ReassessProgressState | null = null;

/**
 * Returns the active in-memory `issue-reassess` progress state.
 */
export function getReassessState(): ReassessProgressState | null {
  return activeReassessState;
}

/**
 * Sets the active in-memory `issue-reassess` progress state.
 */
export function setReassessState(next: ReassessProgressState | null): void {
  activeReassessState = next;
}

/**
 * Strips ANSI escapes, Unicode BiDi overrides, zero-width characters, and C0/C1 controls.
 */
export function sanitizeReassessText(raw: unknown, maxLen: number = 64): string {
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

/**
 * Updates `issue-reassess` progress state when `verdict.json` or `summary.*` is written.
 */
export function observeReassessWrite(
  filePath: unknown,
  content: unknown,
  prev: ReassessProgressState | null
): { nextState: ReassessProgressState | null; changed: boolean } {
  if (typeof filePath !== 'string' || typeof content !== 'string') {
    return { nextState: prev, changed: false };
  }
  const normalizedPath = filePath.replace(/\\/g, '/');

  const verdictMatch = VERDICT_PATH_RE.exec(normalizedPath);
  if (verdictMatch?.[1] && verdictMatch?.[2]) {
    const campaignId = sanitizeReassessText(verdictMatch[1], 48);
    const key = sanitizeReassessText(verdictMatch[2], 32);
    let classification = 'recorded';
    try {
      const parsed = JSON.parse(content) as {
        classification?: unknown;
        outcome?: unknown;
      };
      const rawClass =
        typeof parsed.classification === 'string'
          ? parsed.classification
          : typeof parsed.outcome === 'string'
            ? parsed.outcome
            : 'recorded';
      classification = sanitizeReassessText(rawClass, 32) || 'recorded';
    } catch {
      classification = 'recorded';
    }

    const base: ReassessProgressState =
      prev && prev.campaignId === campaignId && !prev.done
        ? prev
        : {
            campaignId,
            completed: 0,
            lastKey: '',
            lastClassification: '',
            counts: {},
            done: false,
          };

    const nextCounts = {
      ...base.counts,
      [classification]: (base.counts[classification] ?? 0) + 1,
    };

    return {
      nextState: {
        campaignId,
        completed: base.completed + 1,
        lastKey: key,
        lastClassification: classification,
        counts: nextCounts,
        done: false,
      },
      changed: true,
    };
  }

  const summaryMatch = SUMMARY_PATH_RE.exec(normalizedPath);
  if (summaryMatch?.[1] && prev && prev.campaignId === summaryMatch[1]) {
    return {
      nextState: { ...prev, done: true },
      changed: true,
    };
  }

  return { nextState: prev, changed: false };
}

/**
 * Formats the `AbovePrompt` progress band text for an active `issue-reassess` campaign.
 */
export function formatReassessAbovePromptText(
  state: ReassessProgressState | null
): string | null {
  if (!state || state.done || state.completed <= 0) return null;
  const issuePart = state.lastKey ? ` · ${state.lastKey}` : '';
  const classPart = state.lastClassification ? ` (${state.lastClassification})` : '';
  return `reassess (${state.campaignId}): ${state.completed} done${issuePart}${classPart}`;
}
