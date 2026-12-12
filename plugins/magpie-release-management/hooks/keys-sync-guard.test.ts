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
import { handleBashToolCall, register } from './verify-rc-pane.js';

describe('keys-sync hand-off', () => {
  test('stops secret-key exports, secret material and KEYS commits before execution', async () => {
    for (const command of [
      'gpg --armor --export-secret-keys ABCD',
      'printf "%s" "$(gpg --export-secret-key ABCD)"',
      'env LANG=C /usr/bin/gpg2 --export-secret-subkeys=ABCD',
      'cat ~/.gnupg/private-keys-v1.d/ABCD.key',
      'base64 < "$HOME/.gnupg/secring.gpg"',
      'svn commit "/tmp/keys checkout/KEYS" -m "add key"',
      'svn ci KEYS',
      'svnmucc put public.asc https://example.org/project/KEYS',
      'git -C repo add -- dist/KEYS && git commit -m update',
      'git commit -m "Add Alice to KEYS (fingerprint: ABCD)"',
      'git commit --message="Update KEYS"',
      'git commit -- release/KEYS',
      'git push origin keys-sync-abcdef0123456789',
      'gpg --armor --export-secret-k ABCD',
      'git push origin HEAD:refs/heads/keys-sync-abcdef0123456789',
      'timeout 10 gpg --export-secret-keys ABCD',
      'sudo -u rm gpg --export-secret-keys ABCD',
      'bash --noprofile -c "gpg --export-secret-keys ABCD"',
      'echo "`gpg --export-secret-keys ABCD`"',
    ]) {
      const result = await handleBashToolCall({}, { params: { command } }, () => {
        throw new Error('executed ' + command);
      });
      if (!result?.deny?.includes('magpie-release-management')) throw new Error(command);
    }
  });

  test('lets public key checks and normal repository work proceed once', async () => {
    for (const command of [
      'gpg --armor --export ABCD',
      'gpg --list-keys',
      'release-verify list-keys --file /tmp/KEYS',
      'release-management keys-sync render --key-file fetched-key.asc',
      'svn cat https://example.org/project/KEYS',
      'git diff -- KEYS',
      'git add KEYS.md',
      'git commit -m "document KEYS verification"',
      'echo "gpg --export-secret-keys"',
      "echo 'gpg --export-secret-keys `x`'",
      'timeout 10 gpg --export ABCD',
    ]) {
      const event = { command };
      let calls = 0;
      const result = await handleBashToolCall({}, event, (e: unknown) => { calls++; return e; });
      if (calls !== 1 || result !== event) throw new Error(command);
    }
  });

  test('guards private key paths in file tools without blocking public files', async () => {
    const handlers: Record<string, any> = {};
    register((event: string, match: any, handler: any) => {
      if (event === 'tool.call') handlers[match.tool] = handler;
    });
    for (const tool of ['Read', 'Write', 'Edit']) {
      const denied = await handlers[tool]({}, { params: { file_path: '/home/rm/.gnupg/private-keys-v1.d/a.key' } },
        () => { throw new Error(tool); });
      if (!denied?.deny?.includes('private key')) throw new Error(tool);
      const event = { params: { file_path: '/tmp/public.asc' } };
      if (await handlers[tool]({}, event, (e: unknown) => e) !== event) throw new Error(tool);
    }
  });
});
