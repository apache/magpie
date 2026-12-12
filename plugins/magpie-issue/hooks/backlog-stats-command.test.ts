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
  computeBacklogStats,
  formatBacklogStatsReport,
  handleBacklogStatsCommand,
} from './backlog-stats-command.js';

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

describe('backlog-stats-command', () => {
  test('computeBacklogStats buckets ages, stale counts, and top labels', () => {
    const now = Date.parse('2026-12-10T00:00:00Z');
    const stats = computeBacklogStats(
      [
        {
          number: 1,
          createdAt: '2026-12-08T00:00:00Z',
          updatedAt: '2026-12-09T00:00:00Z',
          labels: [{ name: 'bug' }],
        },
        {
          number: 2,
          createdAt: '2026-08-01T00:00:00Z',
          updatedAt: '2026-09-01T00:00:00Z',
          labels: [{ name: 'bug' }, { name: 'docs' }],
        },
      ],
      now
    );
    assertEqual(stats.totalOpen, 2);
    assertEqual(stats.under7d, 1);
    assertEqual(stats.over90d, 1);
    assertEqual(stats.staleOver30d, 1);
    assertEqual(stats.topAreas[0]?.area, 'bug');
    assertEqual(stats.topAreas[0]?.count, 2);
    assertEqual(stats.health, 'needs-attention');

    const report = formatBacklogStatsReport(stats);
    assertOk(report.includes('## Issue Backlog Stats (needs-attention)'));
    assertOk(report.includes('bug (2)'));
  });

  test('handleBacklogStatsCommand parses gh JSON and fails open on error', async () => {
    const ok = await handleBacklogStatsCommand(async () =>
      JSON.stringify([
        {
          number: 10,
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
          labels: [],
        },
      ])
    );
    assertOk(ok.text.includes('**Open issues:** 1'));

    const err = await handleBacklogStatsCommand(async () => {
      throw new Error('gh unavailable');
    });
    assertOk(err.text.includes('Failed to fetch open issues'));
  });
});
