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


const SAFE_HANDLE_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/;

function sanitizeContributorText(raw: unknown, maxLen: number = 100): string {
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

function isValidGitHubHandle(raw: unknown): raw is string {
  return typeof raw === 'string' && SAFE_HANDLE_RE.test(raw);
}

export type IdentityMapContext = 'standalone' | 'onboarding' | 'nomination';
export type IdentityGrade = 'verified' | 'self-declared' | 'name-match' | 'unknown';
export type IdentityDecision =
  | 'accept'
  | 'edit'
  | 'reject'
  | 'ask-contributor'
  | 'leave-unknown';

export interface IdentityMapRow {
  channel: string;
  handle: string;
  candidates: string[];
  source: string;
  grade: IdentityGrade;
  decision: IdentityDecision;
  selectedCandidate?: string;
}

export interface IdentityMapState {
  githubHandle: string;
  displayName: string;
  context: IdentityMapContext;
  cwd?: string;
  notSearched: string[];
  rows: IdentityMapRow[];
  cursor: number;
  submitted: boolean;
  stagedPath?: string;
}

export interface StagedIdentityMapAction {
  version: 1;
  githubHandle: string;
  context: IdentityMapContext;
  decisions: Array<{
    channel: string;
    grade: IdentityGrade;
    decision: IdentityDecision;
    handle: string;
  }>;
}

export const IDENTITY_MAP_COMMAND = 'magpie-identity-map';
export const IDENTITY_MAP_PANE_ID = 'magpie-identity-map-pane';
export const IDENTITY_MAP_QUEUE_FILENAME = '.magpie-identity-map-queue.json';
export const IDENTITY_MAP_ACTION_FILENAME = '.magpie-identity-map-action.json';
export const MAX_IDENTITY_ROWS = 30;

/**
 * Returns the default decision for a row based on its grade and skill context,
 * matching `identity-map` Step 2b.
 */
export function defaultDecisionForGrade(
  grade: IdentityGrade,
  context: IdentityMapContext
): IdentityDecision {
  if (grade === 'verified' || grade === 'self-declared') {
    return 'accept';
  }
  if (grade === 'name-match') {
    return 'reject';
  }
  return context === 'nomination' ? 'leave-unknown' : 'ask-contributor';
}

function isIdentityGrade(raw: unknown): raw is IdentityGrade {
  return (
    raw === 'verified' ||
    raw === 'self-declared' ||
    raw === 'name-match' ||
    raw === 'unknown'
  );
}

function isIdentityContext(raw: unknown): raw is IdentityMapContext {
  return raw === 'standalone' || raw === 'onboarding' || raw === 'nomination';
}

function isIdentityDecision(raw: unknown): raw is IdentityDecision {
  return (
    raw === 'accept' ||
    raw === 'edit' ||
    raw === 'reject' ||
    raw === 'ask-contributor' ||
    raw === 'leave-unknown'
  );
}

/**
 * Parses and sanitizes an identity-map queue payload into `IdentityMapState`.
 * Returns `null` if the payload is malformed or lacks a valid GitHub handle.
 */
export function parseIdentityMapQueue(raw: unknown): IdentityMapState | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  if (!isValidGitHubHandle(obj.githubHandle)) return null;

  const context: IdentityMapContext = isIdentityContext(obj.context)
    ? obj.context
    : 'standalone';
  const displayName = sanitizeContributorText(obj.displayName, 80);

  const notSearched: string[] = Array.isArray(obj.notSearched)
    ? obj.notSearched
        .map((s) => sanitizeContributorText(s, 100))
        .filter((s) => s.length > 0)
        .slice(0, 10)
    : [];

  const rawRows = Array.isArray(obj.rows) ? obj.rows.slice(0, MAX_IDENTITY_ROWS) : [];
  const rows: IdentityMapRow[] = [];
  for (const item of rawRows) {
    if (!item || typeof item !== 'object') continue;
    const r = item as Record<string, unknown>;
    const channel = sanitizeContributorText(r.channel, 32);
    if (!channel) continue;
    const grade: IdentityGrade = isIdentityGrade(r.grade) ? r.grade : 'unknown';
    const handle = sanitizeContributorText(r.handle, 80);
    const source = sanitizeContributorText(r.source, 60);
    const candidates = Array.isArray(r.candidates)
      ? r.candidates
          .map((c) => sanitizeContributorText(c, 60))
          .filter((c) => c.length > 0)
          .slice(0, 10)
      : [];

    let decision = isIdentityDecision(r.decision)
      ? r.decision
      : defaultDecisionForGrade(grade, context);
    if (context === 'nomination' && decision === 'ask-contributor') {
      decision = 'leave-unknown';
    }

    const selectedCandidate =
      typeof r.selectedCandidate === 'string' && candidates.includes(r.selectedCandidate)
        ? r.selectedCandidate
        : candidates[0];

    rows.push({
      channel,
      handle,
      candidates,
      source,
      grade,
      decision,
      selectedCandidate,
    });
  }

  return {
    githubHandle: obj.githubHandle,
    displayName,
    context,
    notSearched,
    rows,
    cursor: 0,
    submitted: false,
  };
}

/**
 * Moves the row cursor by `delta`, clamped to `[0, rows.length - 1]`.
 */
export function moveIdentityCursor(state: IdentityMapState, delta: number): IdentityMapState {
  if (state.rows.length === 0) return { ...state, cursor: 0 };
  const next = Math.max(0, Math.min(state.rows.length - 1, state.cursor + delta));
  return { ...state, cursor: next };
}

/**
 * Sets the decision on the currently focused row, respecting `nomination` context rules.
 */
export function setRowDecision(
  state: IdentityMapState,
  decision: IdentityDecision
): IdentityMapState {
  if (state.rows.length === 0) return state;
  const effective: IdentityDecision =
    state.context === 'nomination' && decision === 'ask-contributor'
      ? 'leave-unknown'
      : decision;
  const rows = state.rows.map((row, idx) =>
    idx === state.cursor ? { ...row, decision: effective } : row
  );
  return { ...state, rows };
}

/**
 * Cycles `selectedCandidate` on the focused `name-match` row.
 */
export function cycleRowCandidate(state: IdentityMapState): IdentityMapState {
  const row = state.rows[state.cursor];
  if (!row || row.candidates.length < 2) return state;
  const currentIdx = row.selectedCandidate
    ? row.candidates.indexOf(row.selectedCandidate)
    : -1;
  const nextCandidate = row.candidates[(currentIdx + 1) % row.candidates.length];
  const rows = state.rows.map((r, idx) =>
    idx === state.cursor ? { ...r, selectedCandidate: nextCandidate } : r
  );
  return { ...state, rows };
}

/**
 * Builds the staged action payload from the current state.
 */
export function buildStagedIdentityAction(state: IdentityMapState): StagedIdentityMapAction {
  return {
    version: 1,
    githubHandle: state.githubHandle,
    context: state.context,
    decisions: state.rows.map((row) => ({
      channel: row.channel,
      grade: row.grade,
      decision: row.decision,
      handle:
        row.grade === 'name-match' && row.selectedCandidate
          ? row.selectedCandidate
          : row.handle,
    })),
  };
}

/**
 * Formats the identity-map state into plain-text lines for the curation pane.
 */
export function renderIdentityMapLines(state: IdentityMapState): string[] {
  const header = `Identity map for @${state.githubHandle}${
    state.displayName ? ` (${state.displayName})` : ''
  }  [context: ${state.context}]`;
  const lines: string[] = [
    header,
    '  Channel        Handle                  Grade           Decision',
    '  ─────────────────────────────────────────────────────────────────────────',
  ];

  state.rows.forEach((row, idx) => {
    const pointer = idx === state.cursor ? '>' : ' ';
    const ch = row.channel.padEnd(13).slice(0, 13);
    const displayHandle =
      row.grade === 'name-match' && row.selectedCandidate
        ? row.selectedCandidate
        : row.handle || '—';
    const h = displayHandle.padEnd(22).slice(0, 22);
    const g = row.grade.padEnd(14).slice(0, 14);
    lines.push(`${pointer} ${ch}  ${h}  ${g}  ${row.decision}`);
  });

  if (state.notSearched.length > 0) {
    lines.push('');
    lines.push(`Not searched: ${state.notSearched.join('; ')}`);
  }

  lines.push('');
  lines.push(
    state.context === 'nomination'
      ? '[↑/↓] move  [a] accept  [e] edit  [r] reject  [l] leave-unknown  [n] next match  [Enter] stage  [q] close'
      : '[↑/↓] move  [a] accept  [e] edit  [r] reject  [x] ask contributor  [n] next match  [Enter] stage  [q] close'
  );
  return lines;
}

function joinPath(dir: string, filename: string): string {
  const trimmed = dir.replace(/[\\/]+$/, '');
  return trimmed ? `${trimmed}/${filename}` : filename;
}

/**
 * Loads `.magpie-identity-map-queue.json` from `cwd` via `$.fs.read` if present and valid.
 */
export async function loadIdentityMapQueue(
  fsApi: { read?: (p: string) => Promise<string> } | undefined,
  cwd: string
): Promise<IdentityMapState | null> {
  if (!fsApi?.read) return null;
  const queuePath = joinPath(cwd, IDENTITY_MAP_QUEUE_FILENAME);
  try {
    const text = await fsApi.read(queuePath);
    const raw = JSON.parse(text);
    return parseIdentityMapQueue(raw);
  } catch {
    return null;
  }
}

/**
 * Handles `/magpie-identity-map` command execution.
 */
export async function handleIdentityMapCommand(
  cwdArg: string,
  readFile: (p: string) => Promise<string>,
  currentState: IdentityMapState | null
): Promise<{
  text: string;
  nextState?: IdentityMapState;
  render?: { title: string; lines: string[] };
}> {
  const cwd = cwdArg || '.';
  const loaded = await loadIdentityMapQueue({ read: readFile }, cwd);
  const nextState = loaded ? { ...loaded, cwd } : undefined;
  const current = nextState ?? currentState;
  if (!current) {
    return {
      text: `No ${IDENTITY_MAP_QUEUE_FILENAME} found in ${cwd}. Run the identity-map skill first to populate candidate mappings.`,
    };
  }
  const lines = renderIdentityMapLines(current);
  return {
    text: lines.join('\n'),
    nextState,
    render: {
      title: `Identity Map (@${current.githubHandle})`,
      lines,
    },
  };
}

/**
 * Handles `ui.render` for the identity-map `Pane`.
 */
export function handleRenderIdentityMapPane(
  e: any,
  next: any,
  state: IdentityMapState | null
): any {
  if (e?.id !== IDENTITY_MAP_PANE_ID) return next();
  if (!state) return next();
  return {
    ...e,
    title: `Identity Map (@${state.githubHandle})`,
    lines: renderIdentityMapLines(state),
  };
}

export type IdentityMapPressEffect =
  | { type: 'close' }
  | { type: 'write-and-close'; path: string; payload: string }
  | { type: 'render'; title: string; lines: string[] }
  | { type: 'pass' };

/**
 * Handles `ui.press` for the identity-map `Pane` and returns the UI/FS effect.
 */
export function handleIdentityMapPress(
  e: any,
  state: IdentityMapState | null
): { effect: IdentityMapPressEffect; nextState?: IdentityMapState } {
  if (e?.id !== IDENTITY_MAP_PANE_ID) return { effect: { type: 'pass' } };
  const key = String(e?.key ?? '').toLowerCase();
  if (!state) {
    return {
      effect: key === 'q' || key === 'escape' ? { type: 'close' } : { type: 'pass' },
    };
  }

  let nextState: IdentityMapState | undefined;
  if (key === 'up' || key === 'k') {
    nextState = moveIdentityCursor(state, -1);
  } else if (key === 'down' || key === 'j') {
    nextState = moveIdentityCursor(state, 1);
  } else if (key === 'a') {
    nextState = setRowDecision(state, 'accept');
  } else if (key === 'e') {
    nextState = setRowDecision(state, 'edit');
  } else if (key === 'r') {
    nextState = setRowDecision(state, 'reject');
  } else if (key === 'x' || key === 'l') {
    nextState = setRowDecision(
      state,
      state.context === 'nomination' ? 'leave-unknown' : 'ask-contributor'
    );
  } else if (key === 'n') {
    nextState = cycleRowCandidate(state);
  } else if (key === 'return' || key === 'enter') {
    const targetCwd = state.cwd ?? '.';
    const actionPath = joinPath(targetCwd, IDENTITY_MAP_ACTION_FILENAME);
    const payload = JSON.stringify(buildStagedIdentityAction(state), null, 2) + '\n';
    return {
      nextState: { ...state, submitted: true, stagedPath: actionPath },
      effect: { type: 'write-and-close', path: actionPath, payload },
    };
  } else if (key === 'q' || key === 'escape') {
    return { effect: { type: 'close' } };
  }

  const rendered = nextState ?? state;
  return {
    nextState,
    effect: {
      type: 'render',
      title: `Identity Map (@${rendered.githubHandle})`,
      lines: renderIdentityMapLines(rendered),
    },
  };
}
