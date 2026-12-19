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

import { describe, test } from 'claude-code/testing';
import {
  IMPORT_MD_ABOVE_PROMPT_ID,
  observeImportMdBashCommand,
  observeImportMdWrite,
  renderImportMdAbovePrompt,
  sanitizeProgressText,
} from './import-md-progress-band.js';

function assertEqual<T>(actual: T, expected: T, msg?: string): void {
  if (actual !== expected) {
    throw new Error(`${msg ?? 'assertEqual'}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

function assertOk(cond: unknown, msg?: string): asserts cond {
  if (!cond) {
    throw new Error(msg ?? 'assertOk failed');
  }
}

describe('import-md-progress-band', () => {
  test('sanitizeProgressText strips ANSI, BiDi, and control characters', () => {
    const cleaned = sanitizeProgressText('SSRF\x1b[31m in \u202Eproxy\n\tendpoint');
    assertEqual(cleaned, 'SSRF in proxy endpoint');
  });

  test('observeImportMdWrite initializes from proposal, updates title, and finishes on recap', () => {
    const proposal = observeImportMdWrite(
      '/tmp/import-md-audit-proposal.json',
      JSON.stringify({ basename: 'audit', findings: [{}, {}, {}] }),
      null
    );
    assertOk(proposal.changed);
    assertOk(proposal.nextState);
    assertEqual(proposal.nextState.total, 3);
    assertEqual(proposal.nextState.completed, 0);

    const initialBand = renderImportMdAbovePrompt(proposal.nextState);
    assertOk(initialBand);
    assertEqual(initialBand.id, IMPORT_MD_ABOVE_PROMPT_ID);
    assertOk(initialBand.text.includes('[0/3] import-md (audit)'));

    const withTitle = observeImportMdWrite(
      '/tmp/import-md-audit-1-title.txt',
      'Path traversal in archive extractor',
      proposal.nextState
    );
    assertOk(withTitle.changed);
    assertEqual(withTitle.nextState?.lastTitle, 'Path traversal in archive extractor');

    const recap = observeImportMdWrite(
      '/tmp/import-md-audit-recap.json',
      '{}',
      withTitle.nextState
    );
    assertOk(recap.changed);
    assertEqual(recap.nextState?.done, true);
    assertEqual(renderImportMdAbovePrompt(recap.nextState), null);
  });

  test('observeImportMdBashCommand tracks rollup-append progress and renders AbovePrompt', () => {
    const step1 = observeImportMdBashCommand(
      '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-import-from-md rollup-append 412 "Import from markdown (audit, finding 1/5)" /tmp/r.md',
      null
    );
    assertOk(step1.changed);
    assertOk(step1.nextState);
    assertEqual(step1.nextState.completed, 1);
    assertEqual(step1.nextState.total, 5);
    assertEqual(step1.nextState.lastIssueNumber, '#412');
    assertEqual(step1.nextState.done, false);

    const band = renderImportMdAbovePrompt(step1.nextState);
    assertOk(band);
    assertEqual(band.text, '[1/5] #412');

    const step5 = observeImportMdBashCommand(
      '~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-tracker --caller security-issue-import-from-md rollup-append 416 "Import from markdown (audit, finding 5/5)" /tmp/r.md',
      step1.nextState
    );
    assertOk(step5.changed);
    assertEqual(step5.nextState?.done, true);
    assertEqual(renderImportMdAbovePrompt(step5.nextState), null);
  });
});
