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

export const SIGNING_WAIT_TOAST =
  'Waiting for hardware key touch/PIN if commit or tag signing is enabled...';

/**
 * Return true when a shell command invokes `git commit` or `git tag` with an
 * explicit signing flag (`-S`, `--gpg-sign`, `-s`, or `--sign`) outside
 * dry-run/help invocations.
 */
export function isSigningGitCommand(command: string): boolean {
  const trimmed = command.trim();
  if (!trimmed) return false;

  // Match `git ... commit ... (-S|--gpg-sign)` or `git ... tag ... (-s|--sign)`
  const match = trimmed.match(
    /(?:^|[;&|]\s*)(?:env\s+(?:\S+=\S+\s+)*)?git\b([^;&|\n]*)/,
  );
  if (!match) return false;

  const rest = match[1];
  if (/\s(--help|-h|--dry-run)\b/.test(rest)) return false;

  if (/\bcommit\b/.test(rest) && /(?:^|\s)(-S|--gpg-sign(?:=\S+)?)(?:\s|$)/.test(rest)) {
    return true;
  }
  if (/\btag\b/.test(rest) && /(?:^|\s)(-s|--sign)(?:\s|$)/.test(rest)) {
    return true;
  }
  return false;
}

export default function register(on: any): void {
  const subscribe = typeof on === 'function' ? on : on?.on?.bind(on);
  if (!subscribe) return;
  subscribe('tool.call', async (e: any, next: (ev: any) => Promise<any>) => {
    if (e?.tool === 'Bash' && typeof e?.input?.command === 'string') {
      if (isSigningGitCommand(e.input.command)) {
        try {
          const ui = (on as any)?.ui ?? (globalThis as any).$?.ui;
          ui?.toast?.({ message: SIGNING_WAIT_TOAST, kind: 'info' });
        } catch {
          // Fail open: toast is strictly advisory.
        }
      }
    }
    return next(e);
  });
}
