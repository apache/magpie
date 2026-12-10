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

export interface ImportMdProgressState {
  basename: string;
  total: number;
  completed: number;
  lastIndex: number;
  lastIssueNumber: string;
  lastTitle: string;
  done: boolean;
}

export const IMPORT_MD_ABOVE_PROMPT_ID = 'magpie-import-md-progress';

let activeImportMdState: ImportMdProgressState | null = null;

/**
 * Returns the active in-memory `issue-import-from-md` progress state.
 */
export function getImportMdState(): ImportMdProgressState | null {
  return activeImportMdState;
}

/**
 * Sets the active in-memory `issue-import-from-md` progress state.
 */
export function setImportMdState(next: ImportMdProgressState | null): void {
  activeImportMdState = next;
}

const PROPOSAL_FILE_RE = /import-md-([A-Za-z0-9._-]+)-proposal\.json$/;
const TITLE_FILE_RE = /import-md-([A-Za-z0-9._-]+)-(\d+)-title\.txt$/;
const RECAP_FILE_RE = /import-md-([A-Za-z0-9._-]+)-recap\.json$/;
const ROLLUP_APPEND_RE =
  /vetted-op-tracker\b[^\n]*\brollup-append\s+(\d+)\s+["']Import from markdown \(([^,)]+),\s*finding\s+(\d+)\/(\d+)\)["']/;

/**
 * Strips ANSI escapes, Unicode BiDi overrides, zero-width characters, and C0/C1 controls.
 */
export function sanitizeProgressText(raw: unknown, maxLen: number = 96): string {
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
 * Updates progress state when `issue-import-from-md` writes proposal, title, or recap files.
 */
export function observeImportMdWrite(
  filePath: unknown,
  content: unknown,
  prev: ImportMdProgressState | null
): { nextState: ImportMdProgressState | null; changed: boolean } {
  if (typeof filePath !== 'string' || typeof content !== 'string') {
    return { nextState: prev, changed: false };
  }
  const normalizedPath = filePath.replace(/\\/g, '/');

  const proposalMatch = PROPOSAL_FILE_RE.exec(normalizedPath);
  if (proposalMatch?.[1]) {
    try {
      const parsed = JSON.parse(content) as {
        basename?: unknown;
        findings?: unknown[];
      };
      const total = Array.isArray(parsed.findings) ? parsed.findings.length : 0;
      if (total <= 0) return { nextState: prev, changed: false };
      const basename = sanitizeProgressText(
        typeof parsed.basename === 'string' ? parsed.basename : proposalMatch[1],
        48
      );
      return {
        nextState: {
          basename: basename || proposalMatch[1],
          total,
          completed: 0,
          lastIndex: 0,
          lastIssueNumber: '',
          lastTitle: '',
          done: false,
        },
        changed: true,
      };
    } catch {
      return { nextState: prev, changed: false };
    }
  }

  const titleMatch = TITLE_FILE_RE.exec(normalizedPath);
  if (titleMatch?.[1] && titleMatch?.[2]) {
    const basename = sanitizeProgressText(titleMatch[1], 48);
    const idx = Number.parseInt(titleMatch[2], 10);
    const title = sanitizeProgressText(content, 80);
    const base: ImportMdProgressState = prev ?? {
      basename,
      total: 0,
      completed: 0,
      lastIndex: 0,
      lastIssueNumber: '',
      lastTitle: '',
      done: false,
    };
    return {
      nextState: {
        ...base,
        basename: base.basename || basename,
        lastIndex: Number.isFinite(idx) ? idx : base.lastIndex,
        lastTitle: title || base.lastTitle,
      },
      changed: true,
    };
  }

  if (RECAP_FILE_RE.test(normalizedPath) && prev) {
    return {
      nextState: { ...prev, done: true },
      changed: true,
    };
  }

  return { nextState: prev, changed: false };
}

/**
 * Updates progress state when `issue-import-from-md` executes `rollup-append` in Step 5d.
 */
export function observeImportMdBashCommand(
  command: unknown,
  prev: ImportMdProgressState | null
): { nextState: ImportMdProgressState | null; changed: boolean } {
  if (typeof command !== 'string') {
    return { nextState: prev, changed: false };
  }
  const match = ROLLUP_APPEND_RE.exec(command);
  if (!match) {
    return { nextState: prev, changed: false };
  }

  const issueNumber = match[1] ?? '';
  const basename = sanitizeProgressText(match[2] ?? '', 48);
  const completed = Number.parseInt(match[3] ?? '0', 10);
  const total = Number.parseInt(match[4] ?? '0', 10);
  if (!Number.isFinite(completed) || !Number.isFinite(total) || total <= 0) {
    return { nextState: prev, changed: false };
  }

  const base: ImportMdProgressState = prev ?? {
    basename,
    total,
    completed: 0,
    lastIndex: 0,
    lastIssueNumber: '',
    lastTitle: '',
    done: false,
  };

  return {
    nextState: {
      ...base,
      basename: basename || base.basename,
      total,
      completed,
      lastIssueNumber: `#${issueNumber}`,
      done: completed >= total,
    },
    changed: true,
  };
}

/**
 * Formats the `AbovePrompt` progress band for an active `issue-import-from-md` batch.
 */
export function renderImportMdAbovePrompt(
  state: ImportMdProgressState | null
): { id: string; text: string } | null {
  if (!state || state.total <= 0 || state.done) return null;
  if (state.completed <= 0) {
    return {
      id: IMPORT_MD_ABOVE_PROMPT_ID,
      text: `[0/${state.total}] import-md (${state.basename}) — applying findings...`,
    };
  }
  const issuePart = state.lastIssueNumber ? `${state.lastIssueNumber} ` : '';
  const titlePart = state.lastTitle ? `— ${state.lastTitle}` : '';
  return {
    id: IMPORT_MD_ABOVE_PROMPT_ID,
    text: `[${state.completed}/${state.total}] ${issuePart}${titlePart}`.trim(),
  };
}
