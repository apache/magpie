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

// Self-contained ambient declaration required by strict plugin validation.
// Companion TypeScript runtime definitions live in types.ts. Both type declarations
// must be kept in sync when modifying the state shape.

declare module 'claude-code' {
  interface PluginState {
    'magpie-pr-management': {
      reviewFindingsState: {
        prNumber?: number;
        prTitle?: string;
        findingsPath?: string;
        sourceHash?: string | null;
        findings: Array<{
          id: string;
          file: string;
          line?: number | null;
          severity: 'blocking' | 'major' | 'minor' | 'nit';
          body: string;
          rule?: string;
          source?: 'primary' | 'adversarial' | 'both';
          fixup?: string | null;
          action: 'accept' | 'skip' | 'edit';
          raw?: unknown;
        }>;
        summary: {
          blockingCount: number;
          majorCount: number;
          minorCount: number;
          nitCount: number;
          total: number;
          anchoredCount: number;
          unanchoredCount: number;
        };
        selectedIndex: number;
        syncError?: string | null;
      } | null;
      triageProgressState: {
        skill: 'pr-triage' | 'pr-stale-sweep' | (string & {});
        total: number;
        evaluated: number;
        dispositions: {
          labeled: number;
          nudged: number;
          closed: number;
          drafted: number;
          approved: number;
        };
        remaining: number;
        currentPr?: {
          number: number;
          title?: string;
        } | null;
        processedPrs?: number[];
        status: 'running' | 'paused' | 'completed';
        updatedAt?: string;
        renderCount?: number;
      } | null;
      prStatsPaneState: {
        repo: string;
        fetchedAt: string;
        cutoff: string;
        jsonPath: string;
        healthRating: string;
        openCount: number;
        closedCount: number;
        readyCount: number;
        untriagedCount: number;
        untriaged4wCount: number;
        engagedCount: number;
        aiTriagedCount: number;
        recommendationCount: number;
        funnel: {
          ready: number;
          responded: number;
          waiting_manual: number;
          waiting_ai: number;
          untriaged: number;
          other: number;
        };
        pressureAreas: Array<{
          area: string;
          score: number;
          contribs: number;
          age_4w: number;
          age_1to4w: number;
          age_rec: number;
        }>;
        weeklyVelocityTotals: {
          merged: number;
          closed_not_merged: number;
        };
        partial: boolean;
        capNote: string | null;
        syncError: string | null;
        isOpen: boolean;
        updatedAt: string;
      } | null;
      mergeCandidates: {
        candidates: Array<{
          number: number;
          title: string;
          bucket: 'ready-to-merge' | 'needs-approval';
          diffSummary: string;
          decision: 'undecided' | 'approve' | 'skip';
        }>;
        cursor: number;
        bucketFilter: 'all' | 'ready-to-merge' | 'needs-approval';
        showDiff: boolean;
        confirmed: boolean;
      } | null;
    };
  }
}
