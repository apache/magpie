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

export type IssueCreateFindingCategory = 'cve-id' | 'secret' | 'private-endpoint' | 'local-path';

export interface IssueCreateFinding {
  category: IssueCreateFindingCategory;
  label: string;
}

export type FsFileReader = (path: string) => Promise<string | null>;

interface Check {
  category: IssueCreateFindingCategory;
  label: string;
  pattern: RegExp;
}

const CHECKS: ReadonlyArray<Check> = [
  { category: 'cve-id', label: 'a CVE id', pattern: /\bCVE-\d{4}-\d{4,}\b/i },
  { category: 'secret', label: 'a GitHub token', pattern: /\bgh[ps]_[A-Za-z0-9]{20,}\b/ },
  { category: 'secret', label: 'an API key', pattern: /\bsk-[A-Za-z0-9_-]{20,}\b/ },
  { category: 'secret', label: 'a Slack token', pattern: /\bxox[bp]-[A-Za-z0-9-]{10,}\b/ },
  {
    category: 'secret',
    label: 'a credential assignment',
    pattern: /\b[A-Z0-9_]*(?:API_KEY|TOKEN|SECRET)\s*=\s*['"]?[A-Za-z0-9_-]{8,}/,
  },
  { category: 'secret', label: 'a bearer token', pattern: /\bAuthorization:\s*Bearer\s+\S+/i },
  {
    category: 'private-endpoint',
    label: 'a private endpoint',
    pattern:
      /\bhttps?:\/\/(?:localhost|127\.0\.0\.1|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b/i,
  },
  {
    category: 'local-path',
    label: 'an absolute home path',
    pattern: /(?:^|[\s"'`=])\/(?:Users|home)\/[^\s"'`]+/,
  },
  {
    category: 'local-path',
    label: 'an absolute Windows home path',
    pattern: /\b[A-Za-z]:\\Users\\[^\s"'`]+/,
  },
];

const ISSUE_CREATE = /\bgh\s+issue\s+create\b/;
const ALLOW_OVERRIDE = /\bMAGPIE_ALLOW_PUBLIC_SCRUB=1\b/;
const SHELL_VALUE = String.raw`(?:"(?:\\.|[^"\\])*")|(?:'[^']*')|(?:\S+)`;

/**
 * Reports the Step 2 public-disclosure categories still present in a title or body.
 * The matched secret is never returned, only its category and a human label.
 */
export function scanIssueText(text: unknown): IssueCreateFinding[] {
  if (typeof text !== 'string' || !text) return [];
  const found: IssueCreateFinding[] = [];
  const seen = new Set<IssueCreateFindingCategory>();
  for (const check of CHECKS) {
    if (seen.has(check.category)) continue;
    if (check.pattern.test(text)) {
      seen.add(check.category);
      found.push({ category: check.category, label: check.label });
    }
  }
  return found;
}

function stripQuotes(value: string): string {
  if (value.length >= 2) {
    const first = value[0];
    const last = value[value.length - 1];
    if ((first === '"' && last === '"') || (first === "'" && last === "'")) {
      return value.slice(1, -1);
    }
  }
  return value;
}

function optionValue(command: string, names: ReadonlyArray<string>): string | null {
  for (const name of names) {
    const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const attached = new RegExp(`(?:^|\\s)${escaped}=(${SHELL_VALUE})`).exec(command);
    if (attached?.[1]) return stripQuotes(attached[1]);
    const spaced = new RegExp(`(?:^|\\s)${escaped}\\s+(${SHELL_VALUE})`).exec(command);
    if (spaced?.[1]) return stripQuotes(spaced[1]);
  }
  return null;
}

function resolveBodyPath(workspaceDir: string, path: string): string {
  if (path.startsWith('/') || /^[A-Za-z]:[\\/]/.test(path)) return path;
  const root = workspaceDir.replace(/[\\/]+$/, '');
  return `${root}/${path.replace(/^\.\//, '')}`;
}

/**
 * Evaluates a Bash command for a `gh issue create` that would publish an
 * unredacted title or body. Returns `blocked: false` for every other command,
 * for a body it cannot read, and when the operator sets the explicit override.
 */
export async function evaluateIssueCreateCommand(
  command: unknown,
  read: FsFileReader,
  workspaceDir: string
): Promise<{ blocked: boolean; reason?: string }> {
  if (typeof command !== 'string' || !ISSUE_CREATE.test(command)) return { blocked: false };
  if (ALLOW_OVERRIDE.test(command)) return { blocked: false };

  let text = '';
  const title = optionValue(command, ['--title', '-t']);
  if (title) text += `${title}\n`;
  const inlineBody = optionValue(command, ['--body', '-b']);
  if (inlineBody) text += `${inlineBody}\n`;
  const bodyFile = optionValue(command, ['--body-file', '-F']);
  if (bodyFile && bodyFile !== '-') {
    try {
      const content = await read(resolveBodyPath(workspaceDir, bodyFile));
      if (content) text += `${content}\n`;
    } catch {
      return { blocked: false };
    }
  }

  const findings = scanIssueText(text);
  if (findings.length === 0) return { blocked: false };
  const labels = findings.map((finding) => finding.label).join(', ');
  return {
    blocked: true,
    reason:
      `magpie-utilities: refusing gh issue create: the title or body still contains ${labels}. ` +
      'Redact it per report-framework-issue Step 2, or prefix the command with ' +
      'MAGPIE_ALLOW_PUBLIC_SCRUB=1 when the content is safe to publish.',
  };
}

/**
 * Registers the public-disclosure guard for `gh issue create`.
 */
export function register(on: any): void {
  on('tool.call', { tool: 'Bash' }, async ($: any, e: any, next: any) => {
    const command = e?.command;
    if (typeof command === 'string') {
      try {
        // gh reads a relative --body-file from the working directory, so resolve it there first.
        let workspaceDir: string | null | undefined;
        try {
          workspaceDir = await $.session.cwd();
        } catch {
          workspaceDir = null;
        }
        if (!workspaceDir) workspaceDir = await $.session.root();
        const read: FsFileReader = async (filePath: string): Promise<string | null> => {
          try {
            return await $.fs.read(filePath);
          } catch {
            return null;
          }
        };
        const result = await evaluateIssueCreateCommand(command, read, workspaceDir ?? '');
        if (result.blocked) {
          return { deny: result.reason ?? 'magpie-utilities: refusing gh issue create' };
        }
      } catch {
        // Fail-open: a guard error must not stop an unrelated command.
      }
    }

    if (typeof next === 'function') {
      return next(e);
    }
  });
}

export default register;
