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
// Why these modes are discouraged: docs/quick-start/security.md.
//
// This file holds the pure decisions only. Every hook, and every function
// that is handed `$`, lives in drift-check.ts, the plugin's one hooks module:
// the oldest Claude Code the framework supports follows `$` only into
// functions declared in the module file itself, never across an import.

export const DOCS_POINTER = 'https://magpie.apache.org/docs/quick-start/security';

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

/** The live permission mode a classic hook input carries, if any. */
export function modeOf(e: unknown): string | undefined {
  if (typeof e !== 'object' || e === null) return undefined;
  const mode = (e as { permission_mode?: unknown }).permission_mode;
  return typeof mode === 'string' ? mode : undefined;
}
