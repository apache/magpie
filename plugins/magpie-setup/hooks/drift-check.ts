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

import { atom, read, update } from 'claude-code';
import { executeMagpieStatus } from './status-command.js';
import { executeWelcomeGuide } from './welcome-guide-command.js';
import { executeMagpieModDoctor } from './mod-doctor.js';
import { evaluateLockWrite } from './lock-write-guard.js';
import { SIGNING_WAIT_TOAST, isSigningGitCommand } from './signing-wait-toast.js';
import {
  SANDBOX_BYPASS_TOAST,
  SKIP_PROMPT_NOTE,
  asksSandboxBypass,
  warningFor,
} from './permission-warning.js';

// ---------------------------------------------------------------------------
// Dangerous-permissions warning. The decisions are pure and live in
// permission-warning.ts; everything handed `$` is declared here, because the
// oldest supported Claude Code follows `$` only into functions of this file.
// ---------------------------------------------------------------------------

export const permissionWarning = atom(
  { plugin: 'magpie-setup', key: 'permissionWarning' },
  null as string | null
);

// Settings read at session start; the module's own variables start over on
// a reload, and the next session.start reads them again.
//
// The live mode is not watched here: a built-in hooks module can consume the
// `classic.*` events before any user-tier mod sees them, and no render surface
// carries the mode, so the warning of record for the live mode is the settings
// hook `permission-mode-warn.sh`. The mod adds the red band for what it can
// see, a settings default of `bypassPermissions`.
let permDefaultMode: string | undefined;
let permDisableBypass: string | undefined;

async function refreshPermissionWarning($: any): Promise<void> {
  const next = warningFor({ defaultMode: permDefaultMode, disableBypass: permDisableBypass });
  const previous = await read($, permissionWarning);
  if (next === previous) return;
  await update($, permissionWarning, () => next);
  if (next !== null) {
    try { $.ui.toast(next); } catch { /* no surface */ }
  }
  try { $.ui.invalidate('ui.render'); } catch { /* fallback */ }
}

/** Settings that switch bypass mode on (or its own warning off) for every session. */
async function checkPermissionSettings($: any): Promise<void> {
  try {
    const permissions = (await $.settings.read({ key: 'permissions' })) ?? {};
    permDefaultMode = typeof permissions.defaultMode === 'string' ? permissions.defaultMode : undefined;
    permDisableBypass = typeof permissions.disableBypassPermissionsMode === 'string'
      ? permissions.disableBypassPermissionsMode : undefined;
    await refreshPermissionWarning($);
    if ((await $.settings.read({ key: 'skipDangerousModePermissionPrompt' })) === true
        && permDisableBypass !== 'disable') {
      try { $.ui.toast(SKIP_PROMPT_NOTE); } catch { /* no surface */ }
    }
  } catch {
    // Safe no-op: the warning is additive, never a gate.
  }
}

/** A Bash call that asks to leave the sandbox: warn, never decide. */
async function warnSandboxBypass($: any, e: any, next: any) {
  if (asksSandboxBypass(e)) {
    try { $.ui.toast(SANDBOX_BYPASS_TOAST); } catch { /* no surface */ }
  }
  return next(e);
}

export const driftNotice = atom(
  { plugin: 'magpie-setup', key: 'driftNotice' },
  null as string | null
);

/**
 * Parses a simple subset of YAML used for apache-magpie.lock files.
 */
function parseYamlLike(content: string): Record<string, any> {
  const result: Record<string, any> = {};
  const lines = content.split('\n');

  let inList = false;
  let currentListKey = '';

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) {
      continue;
    }

    if (line.startsWith('- ')) {
      if (inList && currentListKey) {
        result[currentListKey].push(line.substring(2).trim());
      }
      continue;
    }

    const colonIndex = line.indexOf(':');
    if (colonIndex > 0) {
      const key = line.substring(0, colonIndex).trim();
      const value = line.substring(colonIndex + 1).trim();

      if (!value) {
        inList = true;
        currentListKey = key;
        result[key] = [];
      } else {
        inList = false;
        result[key] = value;
      }
    }
  }

  return result;
}

export interface LockfileData {
  method: string;
  url?: string;
  min_version?: string;
  ref?: string;
  commit?: string;
  plugins?: string[];
}

export function parseLockfile(content: string): LockfileData {
  const parsed = parseYamlLike(content);
  return {
    method: parsed.method,
    url: parsed.url,
    min_version: parsed.min_version,
    ref: parsed.ref,
    commit: parsed.commit,
    plugins: parsed.plugins,
  };
}

export interface LocalLockfileData {
  method: string;
  url?: string;
  source_ref?: string;
  fetched_commit?: string;
}

export function parseLocalLockfile(content: string): LocalLockfileData {
  const parsed = parseYamlLike(content);
  return {
    method: parsed.method,
    url: parsed.url,
    source_ref: parsed.source_ref,
    fetched_commit: parsed.fetched_commit,
  };
}

export interface DriftCheckResult {
  isAdopted: boolean;
  hasDrift: boolean;
  lockVersion?: string;
  currentVersion?: string;
  message?: string;
}

/**
 * Joins path segments normalizing slashes.
 */
export function joinPath(...segments: string[]): string {
  if (segments.length === 0) return '.';
  const parts: string[] = [];
  for (const seg of segments) {
    if (!seg) continue;
    const split = seg.split(/[/\\]+/);
    for (const p of split) {
      if (p === '..') {
        if (parts.length > 0 && parts[parts.length - 1] !== '..') {
          parts.pop();
        } else {
          parts.push('..');
        }
      } else if (p !== '.' && p !== '') {
        parts.push(p);
      } else if (p === '' && parts.length === 0) {
        parts.push(''); // leading slash
      }
    }
  }
  const result = parts.join('/');
  if (result === '') return '/';
  if ((segments[0] ?? '').startsWith('/') && !result.startsWith('/')) {
    return '/' + result;
  }
  return result || '.';
}

export interface Pep440Version {
  epoch: number;
  release: number[];
  pre?: { type: string; num: number };
  post?: number;
  dev?: number;
}

export function parsePep440(v: string): Pep440Version | null {
  let s = v.trim().replace(/^v/i, '');
  if (!s) return null;

  let epoch = 0;
  const epochMatch = s.match(/^(\d+)!/);
  if (epochMatch) {
    // The pattern's (\d+) group always matches when epochMatch does.
    epoch = parseInt(epochMatch[1] ?? '0', 10);
    s = s.slice(epochMatch[0].length);
  }

  // Look for .devN
  let dev: number | undefined = undefined;
  const devMatch = s.match(/[.-]?dev(\d+)?$/i);
  if (devMatch) {
    dev = devMatch[1] !== undefined ? parseInt(devMatch[1], 10) : 0;
    s = s.slice(0, devMatch.index);
  }

  // Look for .postN
  let post: number | undefined = undefined;
  const postMatch = s.match(/[.-]?(post|r|rev)(\d+)?$/i);
  if (postMatch) {
    post = postMatch[2] !== undefined ? parseInt(postMatch[2], 10) : 0;
    s = s.slice(0, postMatch.index);
  }

  // Look for pre-release (a|b|rc|alpha|beta|preview|c)
  let pre: { type: string; num: number } | undefined = undefined;
  const preMatch = s.match(/[.-]?(a|alpha|b|beta|rc|c|preview)(\d+)?$/i);
  if (preMatch) {
    // Group 1 is a required alternation, so it is always set on a match.
    let type = (preMatch[1] ?? '').toLowerCase();
    if (type === 'alpha') type = 'a';
    if (type === 'beta') type = 'b';
    if (type === 'c' || type === 'preview') type = 'rc';
    const num = preMatch[2] !== undefined ? parseInt(preMatch[2], 10) : 0;
    pre = { type, num };
    s = s.slice(0, preMatch.index);
  }

  const parts = s.split('.');
  const release: number[] = [];
  for (const part of parts) {
    if (!part || !/^\d+$/.test(part)) return null;
    release.push(parseInt(part, 10));
  }
  if (release.length === 0) return null;

  return { epoch, release, pre, post, dev };
}

export function comparePep440(aStr: string, bStr: string): number {
  const a = parsePep440(aStr);
  const b = parsePep440(bStr);

  if (!a || !b) {
    return aStr.localeCompare(bStr);
  }

  if (a.epoch !== b.epoch) {
    return a.epoch - b.epoch;
  }

  const maxLen = Math.max(a.release.length, b.release.length);
  for (let i = 0; i < maxLen; i++) {
    const aVal = a.release[i] ?? 0;
    const bVal = b.release[i] ?? 0;
    if (aVal !== bVal) {
      return aVal - bVal;
    }
  }

  const getPhaseRank = (v: Pep440Version) => {
    if (v.dev !== undefined && !v.pre && !v.post) return -1; // e.g. 1.0.dev1
    if (v.pre) {
      if (v.pre.type === 'a') return 0;
      if (v.pre.type === 'b') return 1;
      if (v.pre.type === 'rc') return 2;
    }
    if (v.post !== undefined) return 4; // e.g. 1.0.post1
    return 3; // final release: 1.0
  };

  const aPhase = getPhaseRank(a);
  const bPhase = getPhaseRank(b);

  if (aPhase !== bPhase) {
    return aPhase - bPhase;
  }

  // Same phase comparisons:
  if (aPhase === -1) {
    return (a.dev ?? 0) - (b.dev ?? 0);
  }

  if (a.pre && b.pre) {
    if (a.pre.num !== b.pre.num) {
      return a.pre.num - b.pre.num;
    }
    const aDev = a.dev !== undefined ? a.dev : Infinity;
    const bDev = b.dev !== undefined ? b.dev : Infinity;
    if (aDev !== bDev) {
      return aDev - bDev;
    }
  }

  if (a.post !== undefined && b.post !== undefined) {
    if (a.post !== b.post) {
      return a.post - b.post;
    }
    const aDev = a.dev !== undefined ? a.dev : Infinity;
    const bDev = b.dev !== undefined ? b.dev : Infinity;
    if (aDev !== bDev) {
      return aDev - bDev;
    }
  }

  return 0;
}

/**
 * Resolves the currently executing plugin's version using provided fs adapters.
 */
export async function resolvePluginVersion(
  exists: (p: string) => Promise<boolean>,
  read: (p: string) => Promise<string>,
  pluginDir?: string
): Promise<string | undefined> {
  if (!pluginDir) return undefined;

  const candidatePaths = [
    joinPath(pluginDir, '.claude-plugin', 'plugin.json'),
    joinPath(pluginDir, 'package.json'),
    joinPath(pluginDir, '..', 'package.json'),
    joinPath(pluginDir, '..', '..', 'package.json')
  ];

  for (const p of candidatePaths) {
    try {
      if (await exists(p)) {
        const content = await read(p);
        const parsed = JSON.parse(content);
        if (parsed && typeof parsed.version === 'string' && parsed.version.trim()) {
          return parsed.version.trim();
        }
      }
    } catch {
      // Continue searching next candidate
    }
  }

  return undefined;
}

/**
 * Core deterministic drift check between workspace lockfile and installed plugin/snapshot.
 */
export async function checkSetupDrift(
  exists: (p: string) => Promise<boolean>,
  read: (p: string) => Promise<string>,
  workspaceDir: string,
  pluginDir?: string
): Promise<DriftCheckResult> {
  try {
    if (typeof exists !== 'function' || typeof read !== 'function') {
      return {
        isAdopted: false,
        hasDrift: false,
      };
    }

    const lockPath = joinPath(workspaceDir, '.apache-magpie.lock');

    if (!(await exists(lockPath))) {
      return {
        isAdopted: false,
        hasDrift: false,
      };
    }

    const rawContent = await read(lockPath);
    const content = rawContent.trim();
    if (!content) {
      return {
        isAdopted: true,
        hasDrift: true,
        message:
          'Apache Magpie: Empty `.apache-magpie.lock` detected. Run `/magpie-setup:upgrade` to populate.',
      };
    }

    let lockData: LockfileData;
    try {
      lockData = parseLockfile(content);
    } catch {
      return {
        isAdopted: true,
        hasDrift: true,
        message:
          'Apache Magpie: Malformed `.apache-magpie.lock` detected. Run `/magpie-setup:upgrade` to repair.',
      };
    }

    const method = lockData.method;

    // 1. Method: marketplace (Adoption Floor semantics)
    if (method === 'marketplace') {
      const minVersion = lockData.min_version;
      if (!minVersion) {
        return {
          isAdopted: true,
          hasDrift: true,
          message:
            'Apache Magpie: Malformed `.apache-magpie.lock` (missing min_version). Run `/magpie-setup:upgrade` to repair.',
        };
      }

      const currentVersion = await resolvePluginVersion(exists, read, pluginDir);
      if (currentVersion) {
        // Floor semantics: drift only occurs when installed < min_version
        if (comparePep440(currentVersion, minVersion) < 0) {
          return {
            isAdopted: true,
            hasDrift: true,
            lockVersion: minVersion,
            currentVersion,
            message: `Apache Magpie: Installed plugin version (${currentVersion}) is below adoption floor (${minVersion}). Run \`/magpie-setup:upgrade\` to reconcile.`,
          };
        }

        return {
          isAdopted: true,
          hasDrift: false,
          lockVersion: minVersion,
          currentVersion,
        };
      }

      return {
        isAdopted: true,
        hasDrift: false,
        lockVersion: minVersion,
      };
    }

    // 2. Method: local (the framework checkout's self-adoption). Skills link
    // the in-tree skills/ source, so there is no snapshot that can drift.
    if (method === 'local') {
      return {
        isAdopted: true,
        hasDrift: false,
      };
    }

    // 3. Snapshot methods (git-tag, git-branch, svn-zip)
    if (method === 'git-tag' || method === 'git-branch' || method === 'svn-zip') {
      const localLockPath = joinPath(workspaceDir, '.apache-magpie.local.lock');
      const committedPin = lockData.ref || lockData.commit;

      if (!(await exists(localLockPath))) {
        return {
          isAdopted: true,
          hasDrift: true,
          lockVersion: committedPin,
          message:
            'Apache Magpie: Local snapshot lockfile missing (`.apache-magpie.local.lock`). Run `/magpie-setup:upgrade` to fetch snapshot.',
        };
      }

      const rawLocalContent = await read(localLockPath);
      const localContent = rawLocalContent.trim();
      if (!localContent) {
        return {
          isAdopted: true,
          hasDrift: true,
          lockVersion: committedPin,
          message:
            'Apache Magpie: Empty `.apache-magpie.local.lock` detected. Run `/magpie-setup:upgrade` to refresh.',
        };
      }

      let localData: LocalLockfileData;
      try {
        localData = parseLocalLockfile(localContent);
      } catch {
        return {
          isAdopted: true,
          hasDrift: true,
          lockVersion: committedPin,
          message:
            'Apache Magpie: Malformed `.apache-magpie.local.lock` detected. Run `/magpie-setup:upgrade` to repair.',
        };
      }

      if (method === 'git-tag' || method === 'git-branch') {
        const refMismatch = Boolean(lockData.ref && localData.source_ref && lockData.ref !== localData.source_ref);
        const commitMismatch = Boolean(
          lockData.commit && localData.fetched_commit && lockData.commit !== localData.fetched_commit
        );

        if (refMismatch || commitMismatch) {
          const localPin = localData.source_ref || localData.fetched_commit;
          return {
            isAdopted: true,
            hasDrift: true,
            lockVersion: committedPin,
            message: `Apache Magpie: Snapshot drift detected (${localPin} -> ${committedPin}). Run \`/magpie-setup:upgrade\` to reconcile snapshot and overrides.`,
          };
        }

        return {
          isAdopted: true,
          hasDrift: false,
          lockVersion: committedPin,
        };
      }

      if (method === 'svn-zip') {
        if (lockData.ref && localData.source_ref && lockData.ref !== localData.source_ref) {
          return {
            isAdopted: true,
            hasDrift: true,
            lockVersion: lockData.ref,
            message: `Apache Magpie: Snapshot drift detected (${localData.source_ref} -> ${lockData.ref}). Run \`/magpie-setup:upgrade\` to reconcile snapshot and overrides.`,
          };
        }

        return {
          isAdopted: true,
          hasDrift: false,
          lockVersion: lockData.ref,
        };
      }
    }

    return {
      isAdopted: true,
      hasDrift: true,
      message:
        'Apache Magpie: Malformed `.apache-magpie.lock` (unknown or missing method). Run `/magpie-setup:upgrade` to repair.',
    };
  } catch {
    return {
      isAdopted: false,
      hasDrift: false,
    };
  }
}

const SETUP_WRITE_MARKER = '.apache-magpie-local/setup-write-ok';
const SETUP_WRITE_MARKER_TTL_MS = 10 * 60 * 1000;

/**
 * Allow a lock write only when the lock is being created, or when reconcile
 * just set its short-lived setup-write marker. A stale marker is ignored.
 */
async function lockWriteGuard($: any, e: any, next: any): Promise<any> {
  const target = e?.file_path ?? e?.path;
  const guard = evaluateLockWrite(target);
  if (!guard.blocked) {
    return typeof next === 'function' ? next(e) : undefined;
  }
  try {
    const root = await $.session.root();
    try {
      const marker = await $.fs.stat(`${root}/${SETUP_WRITE_MARKER}`);
      if (Date.now() - marker.mtimeMs <= SETUP_WRITE_MARKER_TTL_MS) {
        return typeof next === 'function' ? next(e) : undefined;
      }
    } catch {
      // No active setup-write marker; fall through to the existence check.
    }
    try {
      await $.fs.stat(target);
    } catch {
      // The lock does not exist yet: adoption and install may create it.
      return typeof next === 'function' ? next(e) : undefined;
    }
  } catch {
    // Fall through to the refusal rather than letting an unknown state through.
  }
  return { deny: guard.reason };
}

/**
 * Event hook registration entry point for Claude Code.
 */
export function register(on: any): void {
  // 0. The dangerous-permissions warning. A plugin loads one hooks module and
  // takes one hook per event, so its hooks are registered here; session.start
  // and the AbovePrompt band below also serve it.
  on('tool.call', { tool: 'Bash' }, warnSandboxBypass);

  // 0b. The committed framework pin is updated through `setup reconcile`, never
  // by a direct file write, so refuse one before it lands.
  on('tool.call', { tool: 'Write' }, lockWriteGuard);
  on('tool.call', { tool: 'Edit' }, lockWriteGuard);

  // 1. Hook session.start to check for lockfile drift and register slash commands
  on('session.start', async ($: any, e: any, next: any) => {
    try {
      await $.command.register({
        name: 'magpie-status',
        description: 'Print Apache Magpie adoption and health dashboard (zero-token)',
        argumentHint: '[--format md|json]',
        immediate: true,
      });
      await $.command.register({
        name: 'magpie-mod-doctor',
        description: 'Audit loaded Claude Code mods for unapproved process or network calls (zero-token)',
        argumentHint: '[--format md|json]',
        immediate: true,
      });
      await $.command.register({
        name: 'magpie-welcome-guide',
        description: 'Show an Apache Magpie welcome guide verbatim (zero-token)',
        argumentHint: '[<family>|list|enable <family>]',
        immediate: true,
      });
    } catch {
      // Safe no-op on command register exception
    }

    try {
      const workspaceDir = await $.session.root();
      const pluginDir = $.plugin.root;

      const result = await checkSetupDrift(
        async (p) => await $.fs.exists(p),
        async (p) => await $.fs.read(p),
        workspaceDir,
        pluginDir
      );

      if (result.hasDrift && result.message) {
        await update($, driftNotice, () => result.message);
        try {
          $.ui.invalidate('ui.render');
        } catch {
          // fallback
        }
      } else {
        await update($, driftNotice, () => null);
      }
    } catch {
      // Safe no-op on exception
    }

    // Settings that put every session in bypassPermissions (permission-warning.ts).
    await checkPermissionSettings($);

    if (typeof next === 'function') {
      return next(e);
    }
  });

  // 2. Hook command.run on magpie-status (zero-token status dashboard)
  on('command.run', { command: 'magpie-status' }, async ($: any, e: any) => {
    try {
      const workspaceDir = await $.session.root();
      const pluginDir = $.plugin.root;
      const scriptPath = joinPath(
        pluginDir,
        'skills',
        'status',
        'scripts',
        'collect_status.py'
      );

      return await executeMagpieStatus(
        (argv, init) => $.process.run(argv, init),
        joinPath(pluginDir, 'launcher', 'magpie-python'),
        scriptPath,
        workspaceDir,
        e.args
      );
    } catch (err: any) {
      return {
        text: `⚠️ Apache Magpie: Unexpected error executing /magpie-status: ${err?.message || String(err)}`,
      };
    }
  });

  // 2b. Hook command.run on magpie-mod-doctor (zero-token mod inspection)
  on('command.run', { command: 'magpie-mod-doctor' }, async ($: any, e: any) => {
    try {
      const workspaceDir = await $.session.root();
      const pluginDir = $.plugin.root;
      const scriptPath = joinPath(
        pluginDir,
        'skills',
        'isolated-setup-verify',
        'scripts',
        'inspect_mods.py'
      );

      return await executeMagpieModDoctor(
        (argv, init) => $.process.run(argv, init),
        joinPath(pluginDir, 'launcher', 'magpie-python'),
        scriptPath,
        workspaceDir,
        e.args
      );
    } catch (err: any) {
      return {
        text: `⚠️ Apache Magpie: Unexpected error executing /magpie-mod-doctor: ${err?.message || String(err)}`,
      };
    }
  });

  // 2c. Hook command.run on magpie-welcome-guide (zero-token welcome guide)
  on('command.run', { command: 'magpie-welcome-guide' }, async ($: any, e: any) => {
    try {
      const workspaceDir = await $.session.root();
      const pluginDir = $.plugin.root;
      return await executeWelcomeGuide(
        (argv, init) => $.process.run(argv, init),
        pluginDir,
        workspaceDir,
        e.args
      );
    } catch (err: any) {
      return {
        text: `⚠️ Apache Magpie: Unexpected error executing /magpie-welcome-guide: ${err?.message || String(err)}`,
      };
    }
  });

  // 3. Hook ui.render to display AbovePrompt drift banner if detected
  on('ui.render', { component: 'AbovePrompt' }, async ($: any, e: any, next: any) => {
    const notice = await read($, driftNotice);

    try {
      const { Box, Text } = $.ui.resolve(e);
      // The dangerous-permissions warning (permission-warning.ts) leads.
      const warning = await read($, permissionWarning);
      const warningRow = Text && warning
        ? Text({ children: [warning], color: 'error', bold: true })
        : null;
      if (Box && Text && (notice || warningRow)) {
        const rows: unknown[] = [];
        if (warningRow) rows.push(warningRow);
        if (notice) {
          rows.push(
            Text({
              children: [`\u26A0 ${notice}`],
              color: 'warning',
              bold: true,
            })
          );
        }
        return Box({
          flexDirection: 'column',
          padding: 0,
          children: rows,
        });
      }
    } catch {
      // Fallback cleanly
    }

    if (typeof next === 'function') {
      return next(e);
    }
  });

  // 4. Hook tool.call to show an advisory toast when git commit/tag signing may wait for hardware key touch/PIN
  on('tool.call', async ($: any, e: any, next: (ev: any) => Promise<any>) => {
    if (e && e.tool === 'Bash' && e.input && typeof e.input.command === 'string') {
      if (isSigningGitCommand(e.input.command)) {
        try {
          $.ui.toast({ message: SIGNING_WAIT_TOAST, kind: 'info' });
        } catch {
          // Fail open: toast is strictly advisory.
        }
      }
    }
    return next(e);
  });
}

export default register;
