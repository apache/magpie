// SPDX-License-Identifier: Apache-2.0
//
// Licensed to the Apache Software Foundation (ASF) under one
// or more contributor license agreements. See the NOTICE file
// distributed with this work for additional information.

import { atom, read, update } from 'claude-code';
import type { StaleSweepCandidate, StaleSweepPaneState } from './types.js';
import { sanitizeIssueTitle } from './issue-sweep-band.js';
import { computePayloadHash } from './duplicate-picker.js';

const CANDIDATE_FILE = /^\.magpie-issue-stale-candidates\.json$/;
const DECISION_FILE_NAME = '.magpie-issue-stale-decisions.json';

export const staleSweepPaneState = atom(
  { plugin: 'magpie-issue', key: 'staleSweepPaneState' },
  null as StaleSweepPaneState | null
);

export async function getStaleSweepPaneState($: any): Promise<StaleSweepPaneState | null> {
  try { return (await read($, staleSweepPaneState)) ?? null; } catch { return null; }
}

export async function setStaleSweepPaneState($: any, state: StaleSweepPaneState | null): Promise<void> {
  try {
    await update($, staleSweepPaneState, () => state);
  } catch { /* fail-open */ }
}

function validCandidate(value: any): value is StaleSweepCandidate {
  return value && Number.isInteger(value.issue_number) && value.issue_number > 0 &&
    typeof value.title === 'string' && value.title.length <= 200 &&
    (value.disposition === 'REQUEST-UPDATE' || value.disposition === 'CLOSE-STALE') &&
    Number.isFinite(value.days_idle) && value.days_idle >= 0;
}

export function parseStaleSweepCandidates(
  content: unknown,
  sourcePath: string = '.magpie-issue-stale-candidates.json'
): StaleSweepPaneState | null {
  if (typeof content !== 'string') return null;
  try {
    const raw = JSON.parse(content);
    if (!raw || raw.schema_version !== 1 || !Array.isArray(raw.candidates)) return null;
    const candidates = raw.candidates.filter(validCandidate).slice(0, 50).map((candidate: StaleSweepCandidate) => ({
      ...candidate,
      title: sanitizeIssueTitle(candidate.title, 160),
    })).filter((candidate: StaleSweepCandidate) => candidate.title.length > 0);
    if (new Set(candidates.map((candidate: StaleSweepCandidate) => candidate.issue_number)).size !== candidates.length) return null;
    if (!candidates.length) return null;
    return { schema_version: 1, candidates, decisions: {}, sourcePath, candidatesSha256: computePayloadHash(content) };
  } catch { return null; }
}

function pathName(path: string): string {
  return path.replace(/\\/g, '/').split('/').pop() ?? '';
}

function normalizePath(path: string): string | null {
  if (!path || path.endsWith('/') || path.endsWith('\\')) return null;
  const normalized = path.replace(/\\/g, '/');
  if (!normalized.startsWith('/') && !/^[A-Za-z]:\//.test(normalized)) return null;
  const parts = normalized.split('/').filter((part) => part && part !== '.');
  if (parts.includes('..')) return null;
  return normalized;
}

async function sessionRoots($: any): Promise<string[]> {
  const roots: string[] = [];
  try {
    const value = await $.session.cwd();
    const normalized = typeof value === 'string' ? normalizePath(value) : null;
    if (normalized) roots.push(normalized);
  } catch { /* fail-closed */ }
  try {
    const value = await $.session.root();
    const normalized = typeof value === 'string' ? normalizePath(value) : null;
    if (normalized) roots.push(normalized);
  } catch { /* fail-closed */ }
  return roots;
}

function isUnderRoot(path: string, roots: string[]): boolean {
  return roots.some((root) => path === root || path.startsWith(`${root}/`));
}

async function resolveWorkspacePath($: any, filePath: string): Promise<string | null> {
  const normalized = normalizePath(filePath);
  if (normalized) return normalized;
  if (filePath !== pathName(filePath)) return null;
  const roots = await sessionRoots($);
  const cwd = roots[0];
  return cwd ? `${cwd}/${filePath}` : null;
}

async function safeDecisionPath($: any, sourcePath: string): Promise<string | null> {
  const normalized = normalizePath(sourcePath);
  const roots = await sessionRoots($);
  if (!normalized || !isUnderRoot(normalized, roots)) return null;
  const parent = normalized.slice(0, normalized.length - pathName(normalized).length);
  const decisionPath = `${parent}${DECISION_FILE_NAME}`;
  try {
    const stat = await $.fs.stat(decisionPath);
    if (!stat || stat.isLink !== false || stat.kind !== 'file') return null;
  } catch (error: any) {
    if (error?.code !== 'ENOENT') return null;
  }
  return decisionPath;
}

async function writeDecisions($: any, state: StaleSweepPaneState): Promise<void> {
  const decisionPath = await safeDecisionPath($, state.sourcePath);
  if (!decisionPath) return;
  try { await $.fs.write(decisionPath, JSON.stringify({
    schema_version: 1,
    source_candidates_sha256: state.candidatesSha256 ?? null,
    decisions: state.decisions,
  }, null, 2)); }
  catch { /* fail-open; the transcript remains the fallback */ }
}

export async function chooseStaleSweepDecision(
  $: any,
  issueNumber: number,
  decision: 'REQUEST-UPDATE' | 'CLOSE-STALE' | 'SKIP'
): Promise<void> {
  const current = await getStaleSweepPaneState($);
  if (!current || !current.candidates.some((candidate) => candidate.issue_number === issueNumber)) return;
  const next = { ...current, decisions: { ...current.decisions, [issueNumber]: decision } };
  await setStaleSweepPaneState($, next);
  await writeDecisions($, next);
  try { $.ui.invalidate('ui.render'); } catch { /* fail-open */ }
}

export function renderStaleSweepPane($: any, e: any, state: StaleSweepPaneState | null): any {
  if (!state?.candidates.length) return null;
  let Box: any; let Text: any; let Button: any;
  try {
    const resolved = $.ui.resolve(e);
    Box = resolved.Box; Text = resolved.Text;
    Button = typeof resolved.Button === 'function' ? resolved.Button : undefined;
  } catch { return null; }
  if (!Box || !Text) return null;

  const children: any[] = [
    Text({ children: ['[Issue Stale Sweep] Review candidates'], bold: true, color: 'info' }),
    Text({ children: ['Choose a proposal for each issue. Actions stage decisions only; the skill remains the fallback.'], color: 'dim' }),
  ];
  for (const candidate of state.candidates) {
    const selected = state.decisions[candidate.issue_number];
    const label = `${candidate.disposition} · ${candidate.days_idle}d idle`;
    const row: any[] = [
      Text({ children: [`#${candidate.issue_number}: ${candidate.title}`], bold: true, strikethrough: selected === 'SKIP' }),
      Text({ children: [label], color: selected ? 'success' : 'dim' }),
    ];
    if (Button) {
      row.push(Box({ flexDirection: 'row', gap: 1, marginTop: 1, children: [
        Button({ key: `stale-nudge-${candidate.issue_number}`, label: 'Nudge', onPress: () => chooseStaleSweepDecision($, candidate.issue_number, 'REQUEST-UPDATE') }),
        Button({ key: `stale-close-${candidate.issue_number}`, label: 'Close stale', onPress: () => chooseStaleSweepDecision($, candidate.issue_number, 'CLOSE-STALE') }),
        Button({ key: `stale-skip-${candidate.issue_number}`, label: 'Skip', onPress: () => chooseStaleSweepDecision($, candidate.issue_number, 'SKIP') }),
      ] }));
    }
    children.push(Box({ flexDirection: 'column', padding: 1, marginBottom: 1, borderStyle: 'single', borderColor: selected ? 'green' : 'cyan', children: row }));
  }
  return Box({ flexDirection: 'column', padding: 1, children });
}

export async function observeStaleSweepWrite($: any, filePath: unknown, content: unknown): Promise<boolean> {
  if (typeof filePath !== 'string') return false;
  const name = pathName(filePath);
  if (!CANDIDATE_FILE.test(name)) return false;
  const normalized = await resolveWorkspacePath($, filePath);
  if (!normalized || !isUnderRoot(normalized, await sessionRoots($))) return false;
  try {
    const stat = await $.fs.stat(normalized);
    if (!stat || stat.isLink !== false || stat.kind !== 'file') return false;
  } catch { return false; }
  const parsed = parseStaleSweepCandidates(content, normalized);
  if (!parsed) return false;
  await setStaleSweepPaneState($, parsed);
  try { await $.ui.open({ id: 'stale-sweep', title: 'Stale Issue Sweep' }); } catch { /* fail-open */ }
  return true;
}

export function registerStaleSweepPane(hooks: any): void {
  hooks('ui.render', { component: 'Pane' }, async ($: any, e: any, next: any) => {
    try {
      if (e?.requestId && e.requestId !== 'stale-sweep') return typeof next === 'function' ? next(e) : undefined;
      if (e?.id && e.id !== 'stale-sweep') return typeof next === 'function' ? next(e) : undefined;
      const pane = renderStaleSweepPane($, e, await getStaleSweepPaneState($));
      if (pane) return pane;
    } catch { /* fail-open */ }
    if (typeof next === 'function') return next(e);
  });

  hooks('tool.call', { tool: 'Write' }, async ($: any, e: any, next: any) => {
    const result = typeof next === 'function' ? await next(e) : undefined;
    try { await observeStaleSweepWrite($, e?.file_path ?? e?.path ?? e?.filePath, e?.content); }
    catch { /* fail-open */ }
    return result;
  });
}

export default registerStaleSweepPane;

export { DECISION_FILE_NAME as DECISION_FILE };
