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

export interface BacklogIssueInput {
  number: number;
  createdAt: string;
  updatedAt: string;
  labels?: Array<{ name?: string }>;
}

export interface BacklogStatsSummary {
  totalOpen: number;
  under7d: number;
  days7to30: number;
  days30to90: number;
  over90d: number;
  staleOver30d: number;
  topAreas: Array<{ area: string; count: number }>;
  health: 'healthy' | 'watch' | 'needs-attention';
}

const MS_PER_DAY = 86_400_000;

/**
 * Computes deterministic open-issue backlog statistics.
 */
export function computeBacklogStats(
  issues: ReadonlyArray<BacklogIssueInput>,
  nowMs: number = Date.now()
): BacklogStatsSummary {
  let under7d = 0;
  let days7to30 = 0;
  let days30to90 = 0;
  let over90d = 0;
  let staleOver30d = 0;
  const areaCounts: Record<string, number> = {};

  for (const issue of issues) {
    const createdMs = Date.parse(issue.createdAt);
    const updatedMs = Date.parse(issue.updatedAt);
    const ageDays = Number.isFinite(createdMs) ? Math.max(0, (nowMs - createdMs) / MS_PER_DAY) : 0;
    const staleDays = Number.isFinite(updatedMs) ? Math.max(0, (nowMs - updatedMs) / MS_PER_DAY) : 0;

    if (ageDays < 7) under7d += 1;
    else if (ageDays < 30) days7to30 += 1;
    else if (ageDays < 90) days30to90 += 1;
    else over90d += 1;

    if (staleDays >= 30) staleOver30d += 1;

    for (const lbl of issue.labels ?? []) {
      const name = typeof lbl?.name === 'string' ? lbl.name.trim() : '';
      if (!name) continue;
      areaCounts[name] = (areaCounts[name] ?? 0) + 1;
    }
  }

  const topAreas = Object.entries(areaCounts)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 5)
    .map(([area, count]) => ({ area, count }));

  const totalOpen = issues.length;
  const staleRatio = totalOpen > 0 ? staleOver30d / totalOpen : 0;
  const health: BacklogStatsSummary['health'] =
    staleRatio >= 0.5 || over90d >= 50
      ? 'needs-attention'
      : staleRatio >= 0.25 || over90d >= 20
        ? 'watch'
        : 'healthy';

  return {
    totalOpen,
    under7d,
    days7to30,
    days30to90,
    over90d,
    staleOver30d,
    topAreas,
    health,
  };
}

/**
 * Formats backlog statistics into a concise Markdown dashboard.
 */
export function formatBacklogStatsReport(stats: BacklogStatsSummary): string {
  const lines = [
    `## Issue Backlog Stats (${stats.health})`,
    '',
    `- **Open issues:** ${stats.totalOpen}`,
    `- **Age:** <7d: ${stats.under7d} · 7–30d: ${stats.days7to30} · 30–90d: ${stats.days30to90} · >90d: ${stats.over90d}`,
    `- **Stale (>=30d without update):** ${stats.staleOver30d}`,
  ];
  if (stats.topAreas.length > 0) {
    lines.push(
      `- **Top labels:** ${stats.topAreas.map((a) => `${a.area} (${a.count})`).join(', ')}`
    );
  }
  return lines.join('\n');
}

/**
 * Runs `/magpie-backlog-stats` using the provided `gh` runner callback.
 */
export async function handleBacklogStatsCommand(
  runGh: (args: string[]) => Promise<string>
): Promise<{ text: string }> {
  try {
    const raw = await runGh([
      'issue',
      'list',
      '--state',
      'open',
      '--limit',
      '200',
      '--json',
      'number,createdAt,updatedAt,labels',
    ]);
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) {
      return { text: 'Could not parse `gh issue list` output.' };
    }
    const stats = computeBacklogStats(parsed as BacklogIssueInput[]);
    return { text: formatBacklogStatsReport(stats) };
  } catch {
    return { text: 'Failed to fetch open issues via `gh issue list`.' };
  }
}
