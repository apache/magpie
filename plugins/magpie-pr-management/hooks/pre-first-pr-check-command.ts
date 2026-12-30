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

export interface PreFirstPrCheckItem {
  name: string;
  status: 'PASS' | 'FAIL' | 'WARN';
  detail: string;
}

const SPDX_RE = /SPDX-License-Identifier:\s*Apache-2\.0/;
const GENERATED_BY_RE = /^Generated-by:\s+\S+/m;
const CO_AUTHORED_AI_RE = /^Co-Authored-By:.*\b(claude|copilot|gpt|gemini|antigravity|cursor|ai)\b/im;
const UNRESOLVED_PLACEHOLDER_RE = /<(?:PROJECT|project|tracker|upstream|default-branch|security-list|private-list|governance-body)>/;

/**
 * Checks whether added files carry an Apache-2.0 SPDX header.
 */
export function checkSpdxHeaders(
  addedFiles: ReadonlyArray<{ path: string; content: string }>
): PreFirstPrCheckItem {
  const missing = addedFiles
    .filter((f) => !SPDX_RE.test(f.content))
    .map((f) => f.path);
  if (missing.length === 0) {
    return {
      name: 'SPDX headers on new files',
      status: 'PASS',
      detail: `${addedFiles.length} new file(s) checked`,
    };
  }
  return {
    name: 'SPDX headers on new files',
    status: 'FAIL',
    detail: `Missing SPDX-License-Identifier: Apache-2.0 in: ${missing.join(', ')}`,
  };
}

/**
 * Checks commit messages for `Generated-by:` trailer and absence of AI `Co-Authored-By:`.
 */
export function checkCommitTrailers(commitMessages: ReadonlyArray<string>): PreFirstPrCheckItem {
  if (commitMessages.length === 0) {
    return {
      name: 'Commit trailers',
      status: 'WARN',
      detail: 'No commits ahead of base branch',
    };
  }
  const hasCoAuthor = commitMessages.some((m) => CO_AUTHORED_AI_RE.test(m));
  if (hasCoAuthor) {
    return {
      name: 'Commit trailers',
      status: 'FAIL',
      detail: 'Found AI Co-Authored-By trailer; use Generated-by: instead',
    };
  }
  const missingGen = commitMessages.filter((m) => !GENERATED_BY_RE.test(m)).length;
  if (missingGen > 0) {
    return {
      name: 'Commit trailers',
      status: 'WARN',
      detail: `${missingGen} commit(s) without Generated-by: trailer (ok if human-authored)`,
    };
  }
  return {
    name: 'Commit trailers',
    status: 'PASS',
    detail: `${commitMessages.length} commit(s) checked`,
  };
}

/**
 * Checks added diff lines for unresolved Magpie `<placeholder>` tokens.
 */
export function checkUnresolvedPlaceholders(addedLines: ReadonlyArray<string>): PreFirstPrCheckItem {
  const hits = addedLines.filter((line) => UNRESOLVED_PLACEHOLDER_RE.test(line));
  if (hits.length === 0) {
    return {
      name: 'Placeholder convention',
      status: 'PASS',
      detail: 'No unresolved <placeholder> tokens in added lines',
    };
  }
  return {
    name: 'Placeholder convention',
    status: 'WARN',
    detail: `${hits.length} added line(s) contain <placeholder> tokens`,
  };
}

/**
 * Formats the pre-first-pr-check items into a deterministic Markdown checklist.
 */
export function formatPreFirstPrChecklist(items: ReadonlyArray<PreFirstPrCheckItem>): string {
  const lines = ['## Pre-First-PR Checklist', ''];
  for (const item of items) {
    lines.push(`- **[${item.status}]** ${item.name}: ${item.detail}`);
  }
  return lines.join('\n');
}

/**
 * Runs `/magpie-pre-first-pr-check` using the provided git/fs callbacks.
 */
export async function handlePreFirstPrCheckCommand(
  runGit: (args: string[]) => Promise<string>,
  readFile: (path: string) => Promise<string>
): Promise<{ text: string }> {
  // The published topic branch can track a fork whose main is behind the project.
  const upstream = await runGit(['rev-parse', '--verify', '--quiet', '--end-of-options', 'main@{upstream}'])
    .catch(() => '');
  const base = upstream.trim() || 'origin/main';
  let addedPaths: string[] = [];
  try {
    const out = await runGit(['diff', '--name-only', '--diff-filter=A', `${base}...HEAD`]);
    addedPaths = out
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter((s) => s.length > 0 && /\.(py|ts|js|md|sh|yml|yaml)$/.test(s));
  } catch {
    addedPaths = [];
  }

  const addedFiles: Array<{ path: string; content: string }> = [];
  for (const p of addedPaths.slice(0, 20)) {
    try {
      const content = await readFile(p);
      addedFiles.push({ path: p, content });
    } catch {
      // skip unreadable file
    }
  }

  let commitMessages: string[] = [];
  try {
    const logOut = await runGit(['log', '--format=%B---MAGPIE-COMMIT-SEP---', `${base}..HEAD`]);
    commitMessages = logOut
      .split('---MAGPIE-COMMIT-SEP---')
      .map((s) => s.trim())
      .filter((s) => s.length > 0);
  } catch {
    commitMessages = [];
  }

  let addedLines: string[] = [];
  try {
    const diffOut = await runGit(['diff', `${base}...HEAD`]);
    addedLines = diffOut
      .split(/\r?\n/)
      .filter((l) => l.startsWith('+') && !l.startsWith('+++'));
  } catch {
    addedLines = [];
  }

  const items = [
    checkSpdxHeaders(addedFiles),
    checkCommitTrailers(commitMessages),
    checkUnresolvedPlaceholders(addedLines),
  ];
  return { text: formatPreFirstPrChecklist(items) };
}
