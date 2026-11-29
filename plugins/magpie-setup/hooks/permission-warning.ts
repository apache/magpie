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

// Warns, loudly and without a dismiss button, while the session runs with
// permissions skipped (`--dangerously-skip-permissions`, `bypassPermissions`),
// and on every Bash call that asks to leave the sandbox. Observe-only: it
// never approves, denies or rewrites a call, so the guard, the settings hooks
// and the permission rules decide exactly as they would without it.
// Why these modes are discouraged: docs/quick-start.md#choosing-how-much-it-asks.

import { atom, read, update } from 'claude-code';

export const permissionWarning = atom(
  { plugin: 'magpie-setup', key: 'permissionWarning' },
  null as string | null
);

export const DOCS_POINTER = 'docs/quick-start.md#choosing-how-much-it-asks';

export const BYPASS_MODE_WARNING =
  '!!! PERMISSIONS SKIPPED (bypassPermissions): every call no ask/deny rule names runs without asking you. ' +
  'Magpie reads text from strangers, so one prompt injection can act in your name. ' +
  'Restart without --dangerously-skip-permissions and use /sandbox auto-allow instead. ' +
  `See ${DOCS_POINTER} !!!`;

export const DEFAULT_MODE_WARNING =
  '!!! Your settings start every session in bypassPermissions (permissions.defaultMode). ' +
  'Remove it, and set permissions.disableBypassPermissionsMode to "disable". ' +
  `See ${DOCS_POINTER} !!!`;

export const SKIP_PROMPT_NOTE =
  'Apache Magpie: skipDangerousModePermissionPrompt is set, so bypass mode starts without its own warning. ' +
  `Consider permissions.disableBypassPermissionsMode: "disable" instead (${DOCS_POINTER}).`;

export const SANDBOX_BYPASS_TOAST =
  '!!! SANDBOX BYPASS requested (dangerouslyDisableSandbox): this command would run outside the sandbox. ' +
  'Deny it unless you know why it needs to. !!!';

export interface PermissionPosture {
  /** The live mode from a classic hook input (`permission_mode`), if seen. */
  mode?: string;
  /** `permissions.defaultMode` from the merged settings, if any. */
  defaultMode?: string;
  /** `permissions.disableBypassPermissionsMode` from the merged settings. */
  disableBypass?: string;
}

/**
 * The band text for a posture, or null when nothing dangerous is in force.
 * The live mode wins: it is what the session is doing now.
 */
export function warningFor(posture: PermissionPosture): string | null {
  if (posture.mode === 'bypassPermissions') {
    return BYPASS_MODE_WARNING;
  }
  if (posture.mode === undefined && posture.defaultMode === 'bypassPermissions'
      && posture.disableBypass !== 'disable') {
    return DEFAULT_MODE_WARNING;
  }
  return null;
}

/** True when a Bash tool input asks to run outside the sandbox. */
export function asksSandboxBypass(input: unknown): boolean {
  return typeof input === 'object' && input !== null
    && (input as { dangerouslyDisableSandbox?: unknown }).dangerouslyDisableSandbox === true;
}

function modeOf(e: unknown): string | undefined {
  if (typeof e !== 'object' || e === null) return undefined;
  const mode = (e as { permission_mode?: unknown }).permission_mode;
  return typeof mode === 'string' ? mode : undefined;
}

// Settings read at session start; the module's own variables start over on
// a reload, and the next session.start reads them again.
let defaultMode: string | undefined;
let disableBypass: string | undefined;
let lastMode: string | undefined;

async function refreshWarning($: any, mode: string | undefined): Promise<void> {
  const next = warningFor({ mode, defaultMode, disableBypass });
  const previous = await read($, permissionWarning);
  if (next === previous) return;
  await update($, permissionWarning, () => next);
  if (next !== null && mode !== lastMode) {
    try { $.ui.toast(next); } catch { /* no surface */ }
  }
  try { $.ui.invalidate('ui.render'); } catch { /* fallback */ }
}

/**
 * Settings that switch bypass mode on (or its own warning off) for every
 * session. Called from the plugin's one `session.start` hook (drift-check.ts):
 * an event takes one hook per plugin.
 */
export async function checkPermissionSettings($: any): Promise<void> {
  try {
    const permissions = (await $.settings.read({ key: 'permissions' })) ?? {};
    defaultMode = typeof permissions.defaultMode === 'string' ? permissions.defaultMode : undefined;
    disableBypass = typeof permissions.disableBypassPermissionsMode === 'string'
      ? permissions.disableBypassPermissionsMode : undefined;
    await refreshWarning($, undefined);
    if ((await $.settings.read({ key: 'skipDangerousModePermissionPrompt' })) === true
        && disableBypass !== 'disable') {
      try { $.ui.toast(SKIP_PROMPT_NOTE); } catch { /* no surface */ }
    }
  } catch {
    // Safe no-op: the warning is additive, never a gate.
  }
}

/**
 * The live mode. Classic hook inputs carry `permission_mode`, the
 * `--dangerously-skip-permissions` flag and a mid-session switch included.
 */
export async function observePermissionMode($: any, e: any, next: any) {
  try {
    const mode = modeOf(e);
    if (mode !== undefined) {
      await refreshWarning($, mode);
      lastMode = mode;
    }
  } catch {
    // Safe no-op.
  }
  return next(e);
}

/** A Bash call that asks to leave the sandbox: warn, never decide. */
export async function warnSandboxBypass($: any, e: any, next: any) {
  if (asksSandboxBypass(e)) {
    try { $.ui.toast(SANDBOX_BYPASS_TOAST); } catch { /* no surface */ }
  }
  return next(e);
}

/**
 * The warning's row for the band above the prompt, or null when there is
 * none. The plugin's one `AbovePrompt` hook (drift-check.ts) draws it first,
 * above the drift notice.
 */
export async function permissionWarningRow($: any, Text: any): Promise<unknown | null> {
  const warning = await read($, permissionWarning);
  if (!warning) return null;
  return Text({ children: [warning], color: 'error', bold: true });
}

/**
 * Registers the hooks only this module owns. `session.start` and the
 * `AbovePrompt` band belong to drift-check.ts, which calls in here.
 */
export function register(on: any): void {
  on('classic.SessionStart', observePermissionMode);
  on('classic.UserPromptSubmit', observePermissionMode);
  on('classic.PostToolUse', observePermissionMode);
  on('tool.call', { tool: 'Bash' }, warnSandboxBypass);
}

export default register;
