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
import { sanitizeIssueTitle } from './sanitize-text.js';

function assertEqual(actual: unknown, expected: unknown): void {
  if (actual !== expected) {
    throw new Error(`Expected ${JSON.stringify(expected)} but got ${JSON.stringify(actual)}`);
  }
}

describe('sanitizeIssueTitle', () => {
  test('strips ANSI CSI and OSC sequences', () => {
    const untrusted = '\x1b[31;1mMalicious\x1b[0m \x1b]0;Title\x07Issue';
    assertEqual(sanitizeIssueTitle(untrusted), 'Malicious Issue');
  });

  test('strips Unicode bidirectional overrides and format controls', () => {
    const untrusted = 'Safe\u202E\u2066reversed\u2069\u200Etitle\u200Bzero';
    assertEqual(sanitizeIssueTitle(untrusted), 'Safereversedtitlezero');
  });

  test('strips C0 and C1 control characters and line separators', () => {
    const untrusted = 'Line1\r\nLine2\x00\x1f\x7f';
    assertEqual(sanitizeIssueTitle(untrusted), 'Line1Line2');
  });

  test('strips markdown delimiters and HTML tags', () => {
    const untrusted = '`Code` <script>alert(1)</script> "quoted"';
    assertEqual(sanitizeIssueTitle(untrusted), 'Code scriptalert(1)/script quoted');
  });

  test('truncates at maxLen boundary', () => {
    assertEqual(sanitizeIssueTitle('A'.repeat(60), 40), 'A'.repeat(40));
  });

  test('returns empty string on non-string input', () => {
    assertEqual(sanitizeIssueTitle(null), '');
    assertEqual(sanitizeIssueTitle(undefined), '');
    assertEqual(sanitizeIssueTitle(12345), '');
  });
});
