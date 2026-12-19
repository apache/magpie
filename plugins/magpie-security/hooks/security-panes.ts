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

/**
 * The magpie-security Claude Code mod: the Local Security Triage Queue pane,
 * the scan curation pane, and the import-md progress band above the prompt.
 *
 * Display only. The public-surface scrub is not a mod: it is the agent-guard
 * guard `skills/issue-fix/guards/public_surface.py`, which runs in every
 * harness agent-guard covers.
 */

import {
  getImportMdState,
  observeImportMdBashCommand,
  renderImportMdAbovePrompt,
  setImportMdState,
} from './import-md-progress-band.js';
import { register as registerScanCurationPane } from './scan-curation-pane.js';
import { register as registerSecurityTriageQueuePane } from './security-triage-queue-pane.js';

/** Advances the import-md progress band from a Bash command, and passes the call on. */
export function handleImportMdBashToolCall($: any, e: any, next: any): unknown {
  const command = e?.command;
  if (typeof command === 'string') {
    const observed = observeImportMdBashCommand(command, getImportMdState());
    if (observed.changed) {
      setImportMdState(observed.nextState);
      try {
        $.ui.invalidate({ component: 'AbovePrompt' });
      } catch {
        // $.ui may be absent in mock harnesses
      }
    }
  }
  if (typeof next === 'function') {
    return next(e);
  }
}

export function register(on: any): void {
  on('tool.call', { tool: 'Bash' }, handleImportMdBashToolCall);

  on('ui.render', { component: 'AbovePrompt' }, (_$: any, _e: any, next: any) => {
    const rendered = renderImportMdAbovePrompt(getImportMdState());
    if (rendered) {
      return rendered;
    }
    if (typeof next === 'function') {
      return next();
    }
  });

  registerSecurityTriageQueuePane(on);
  registerScanCurationPane(on);
}

export default register;
