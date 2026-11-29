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
  BYPASS_MODE_WARNING,
  DEFAULT_MODE_WARNING,
  DOCS_POINTER,
  asksSandboxBypass,
  warningFor,
} from './permission-warning.js';

function assertStrictEqual(actual: any, expected: any, message?: string): void {
  if (actual !== expected) {
    throw new Error(message || `Expected ${JSON.stringify(expected)} but got ${JSON.stringify(actual)}`);
  }
}

describe('permission-warning mod', () => {
  test('the live bypassPermissions mode warns', () => {
    assertStrictEqual(warningFor({ mode: 'bypassPermissions' }), BYPASS_MODE_WARNING);
  });

  test('the live mode wins over a bypass default', () => {
    assertStrictEqual(warningFor({ mode: 'default', defaultMode: 'bypassPermissions' }), null);
    assertStrictEqual(warningFor({ mode: 'bypassPermissions', defaultMode: 'default' }), BYPASS_MODE_WARNING);
  });

  test('a bypass default warns until the live mode is known', () => {
    assertStrictEqual(warningFor({ defaultMode: 'bypassPermissions' }), DEFAULT_MODE_WARNING);
  });

  test('a bypass default that policy disables does not warn', () => {
    assertStrictEqual(
      warningFor({ defaultMode: 'bypassPermissions', disableBypass: 'disable' }),
      null
    );
  });

  test('the safe modes do not warn', () => {
    for (const mode of ['default', 'acceptEdits', 'plan', 'auto', 'dontAsk']) {
      assertStrictEqual(warningFor({ mode }), null, `mode ${mode} warned`);
    }
    assertStrictEqual(warningFor({}), null);
  });

  test('the warnings point at the quick-start section', () => {
    assertStrictEqual(BYPASS_MODE_WARNING.includes(DOCS_POINTER), true);
    assertStrictEqual(DEFAULT_MODE_WARNING.includes(DOCS_POINTER), true);
    assertStrictEqual(BYPASS_MODE_WARNING.startsWith('!!!'), true);
  });

  describe('hooks, through the plugin', () => {
    function engineBeneath(on: any, toasts: string[]): void {
      on('ui.render', () => ({ type: 'Box', children: [] }));
      on('ui.toast', (_: any, e: any) => {
        toasts.push(String(e?.text ?? e?.message ?? e));
        return { value: undefined };
      });
      on('ui.invalidate', () => ({ value: undefined }));
      on('tool.call', () => ({ result: {} }));
      on('classic.UserPromptSubmit', () => ({}));
    }

    test('a prompt submitted in bypassPermissions puts the warning above the prompt', async ($: any, on: any) => {
      const toasts: string[] = [];
      engineBeneath(on, toasts);

      await $.classic.UserPromptSubmit({ prompt: 'hi', permission_mode: 'bypassPermissions' });

      for (const surface of ['terminal', 'desktop'] as const) {
        const ui = await $.ui.mount({ plugin: 'magpie-setup', surface, component: 'AbovePrompt', props: {} });
        const found = await ui.find({ type: 'Text', text: /PERMISSIONS SKIPPED/ });
        assertStrictEqual(Boolean(found), true, `warning not drawn on ${surface}`);
        await ui.unmount();
      }
      assertStrictEqual(toasts.some(t => t.includes('PERMISSIONS SKIPPED')), true, 'no toast on entering bypass');
    });

    test('a prompt in a safe mode draws no warning', async ($: any, on: any) => {
      const toasts: string[] = [];
      engineBeneath(on, toasts);

      await $.classic.UserPromptSubmit({ prompt: 'hi', permission_mode: 'default' });

      const ui = await $.ui.mount({ plugin: 'magpie-setup', surface: 'terminal', component: 'AbovePrompt', props: {} });
      assertStrictEqual(await ui.find({ type: 'Text', text: /PERMISSIONS SKIPPED/ }), undefined);
      await ui.unmount();
      assertStrictEqual(toasts.length, 0);
    });

    test('leaving bypassPermissions clears the warning', async ($: any, on: any) => {
      const toasts: string[] = [];
      engineBeneath(on, toasts);

      await $.classic.UserPromptSubmit({ prompt: 'a', permission_mode: 'bypassPermissions' });
      await $.classic.UserPromptSubmit({ prompt: 'b', permission_mode: 'default' });

      const ui = await $.ui.mount({ plugin: 'magpie-setup', surface: 'terminal', component: 'AbovePrompt', props: {} });
      assertStrictEqual(await ui.find({ type: 'Text', text: /PERMISSIONS SKIPPED/ }), undefined);
      await ui.unmount();
    });

    test('a Bash call asking to leave the sandbox toasts and still runs', async ($: any, on: any) => {
      const toasts: string[] = [];
      engineBeneath(on, toasts);

      const ran = await $.tool.call({ tool: 'Bash', command: 'ls', dangerouslyDisableSandbox: true });

      assertStrictEqual(ran?.deny, undefined, 'the mod must never deny');
      assertStrictEqual(toasts.some(t => t.includes('SANDBOX BYPASS')), true, 'no sandbox-bypass toast');
    });
  });

  test('only an explicit dangerouslyDisableSandbox: true is a bypass ask', () => {
    assertStrictEqual(asksSandboxBypass({ command: 'ls', dangerouslyDisableSandbox: true }), true);
    assertStrictEqual(asksSandboxBypass({ command: 'ls', dangerouslyDisableSandbox: false }), false);
    assertStrictEqual(asksSandboxBypass({ command: 'ls', dangerouslyDisableSandbox: 'true' }), false);
    assertStrictEqual(asksSandboxBypass({ command: 'ls' }), false);
    assertStrictEqual(asksSandboxBypass(null), false);
  });
});
