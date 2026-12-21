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
const SHELL_OPERATORS = new Set([';', '&', '|', '(', ')', '<', '>', '\n']);
const ANSI_C_ESCAPES: Record<string, string> = {
  a: '\x07', b: '\b', e: '\x1b', E: '\x1b', f: '\f', n: '\n', r: '\r', t: '\t', v: '\v',
  '\\': '\\', "'": "'", '"': '"', '?': '?',
};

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

/** Decodes the body of a `$'...'` word from `start` (just past the opening quote); returns the text and the index past the closing quote. */
function readAnsiC(command: string, start: number): [string, number] {
  let out = '';
  let i = start;
  while (i < command.length && command.charAt(i) !== "'") {
    const ch = command.charAt(i);
    if (ch !== '\\' || i + 1 >= command.length) {
      out += ch;
      i += 1;
      continue;
    }
    const next = command.charAt(i + 1);
    if (next in ANSI_C_ESCAPES) {
      out += ANSI_C_ESCAPES[next];
      i += 2;
    } else if (next === 'x' && /^[0-9A-Fa-f]{1,2}/.test(command.slice(i + 2))) {
      const hex = /^[0-9A-Fa-f]{1,2}/.exec(command.slice(i + 2))![0];
      out += String.fromCharCode(parseInt(hex, 16));
      i += 2 + hex.length;
    } else if ((next === 'u' || next === 'U') && /^[0-9A-Fa-f]{1,8}/.test(command.slice(i + 2))) {
      const hex = /^[0-9A-Fa-f]{1,8}/.exec(command.slice(i + 2))![0].slice(0, next === 'u' ? 4 : 8);
      const code = parseInt(hex, 16);
      out += code <= 0x10ffff ? String.fromCodePoint(code) : '';
      i += 2 + hex.length;
    } else if (/[0-7]/.test(next)) {
      const oct = /^[0-7]{1,3}/.exec(command.slice(i + 1))![0];
      out += String.fromCharCode(parseInt(oct, 8) & 0xff);
      i += 1 + oct.length;
    } else {
      out += `\\${next}`;
      i += 2;
    }
  }
  return [out, i + 1];
}

/**
 * Splits a command into the words the shell passes on, so a value built from
 * adjacent quoted and unquoted pieces (`"a "'b'c`) is read as the one argument
 * `gh` receives. Handles single quotes, double quotes with their backslash
 * rules, `$'...'` escapes, `$"..."`, and unquoted backslashes; control
 * operators end a word and are returned as words of their own.
 */
export function shellWords(command: string): string[] {
  const words: string[] = [];
  let word = '';
  let inWord = false;
  const flush = () => {
    if (inWord) words.push(word);
    word = '';
    inWord = false;
  };
  let i = 0;
  while (i < command.length) {
    const ch = command.charAt(i);
    if (ch === "'") {
      const end = command.indexOf("'", i + 1);
      const stop = end === -1 ? command.length : end;
      word += command.slice(i + 1, stop);
      inWord = true;
      i = stop + 1;
    } else if (ch === '$' && command.charAt(i + 1) === "'") {
      const [text, next] = readAnsiC(command, i + 2);
      word += text;
      inWord = true;
      i = next;
    } else if (ch === '"' || (ch === '$' && command.charAt(i + 1) === '"')) {
      i += ch === '$' ? 2 : 1;
      while (i < command.length && command.charAt(i) !== '"') {
        if (command.charAt(i) === '\\' && i + 1 < command.length && '"\\$`\n'.includes(command.charAt(i + 1))) {
          if (command.charAt(i + 1) !== '\n') word += command.charAt(i + 1);
          i += 2;
        } else {
          word += command.charAt(i);
          i += 1;
        }
      }
      inWord = true;
      i += 1;
    } else if (ch === '\\') {
      if (i + 1 < command.length && command.charAt(i + 1) !== '\n') word += command.charAt(i + 1);
      inWord = inWord || command.charAt(i + 1) !== '\n';
      i += 2;
    } else if (SHELL_OPERATORS.has(ch)) {
      flush();
      words.push(ch);
      i += 1;
    } else if (/\s/.test(ch)) {
      flush();
      i += 1;
    } else {
      word += ch;
      inWord = true;
      i += 1;
    }
  }
  flush();
  return words;
}

/**
 * Every value given to one of the options, in each spelling `gh` accepts:
 * `--name value`, `--name=value`, `-x value`, `-xvalue` and `-x=value`.
 * Repeated options are all returned, so no occurrence goes unscanned.
 */
function optionValues(words: ReadonlyArray<string>, long: string, short: string): string[] {
  const values: string[] = [];
  for (let i = 0; i < words.length; i += 1) {
    const word = words[i] ?? '';
    if (word === long || word === short) {
      const next = words[i + 1];
      if (next !== undefined && !SHELL_OPERATORS.has(next)) {
        values.push(next);
        i += 1;
      }
    } else if (word.startsWith(`${long}=`)) {
      values.push(word.slice(long.length + 1));
    } else if (word.startsWith(short) && word.length > short.length && !word.startsWith('--')) {
      const rest = word.slice(short.length);
      values.push(rest.startsWith('=') ? rest.slice(1) : rest);
    }
  }
  return values;
}

function isIssueCreate(command: string, words: ReadonlyArray<string>): boolean {
  if (ISSUE_CREATE.test(command)) return true;
  for (let i = 0; i + 2 < words.length; i += 1) {
    if (/(?:^|\/)gh$/.test(words[i] ?? '') && words[i + 1] === 'issue' && words[i + 2] === 'create') return true;
  }
  return false;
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
  if (typeof command !== 'string') return { blocked: false };
  const words = shellWords(command);
  if (!isIssueCreate(command, words)) return { blocked: false };
  if (ALLOW_OVERRIDE.test(command)) return { blocked: false };

  let text = '';
  for (const title of optionValues(words, '--title', '-t')) text += `${title}\n`;
  for (const inlineBody of optionValues(words, '--body', '-b')) text += `${inlineBody}\n`;
  for (const bodyFile of optionValues(words, '--body-file', '-F')) {
    if (!bodyFile || bodyFile === '-') continue;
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
