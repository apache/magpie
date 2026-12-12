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
import { handleBashToolCall } from './verify-rc-pane.js';

describe('release promotion hand-off', () => {
  test('refuses the operator commands before executing any part of the call', async () => {
    for (const command of [
      "svn mv \\\n 'https://dist.apache.org/repos/dist/dev/p/1.2-rc1/' \\\n 'https://dist.apache.org/repos/dist/release/p/1.2/' -m 'Promoting p'",
      'cd repo && /usr/bin/svn move dist/dev/p dist/release/p',
      'svn copy staging ^/dist/release/incubator/p/1.2',
      'svnmucc put file https://example.org/dist/release/p/file',
      'gh release edit v1.2-rc1 --repo org/p --draft=false --prerelease=false --tag 1.2',
      'gh -R org/p release create v1.2',
      'gh release edit v1.2 --draft false',
      'aws s3 mv s3://bucket/2026-11-30-rc1/ s3://bucket/2026-11-30/ --recursive',
      'aws s3 mv s3://bucket/rel/1.2-rc2/ s3://bucket/rel/1.2/ --recursive',
      'aws --profile rm s3 mv s3://bucket/dev/1.2-incubating-rc2/ s3://bucket/release/1.2/ --recursive',
      'bash -c "atr release finish p 1.2"',
      'echo "$(svn mv dist/dev/p dist/release/p)"',
      'gh release edit v1.2 --draft=f',
      'gh release edit v1.2 --prerelease=0',
      'sudo -u root svn mv dist/dev/p dist/release/p',
      'timeout 60 svn mv dist/dev/p dist/release/p',
      "bash --noprofile -c 'svn mv dist/dev/p dist/release/p'",
      'echo "`svn mv dist/dev/p dist/release/p`"',
    ]) {
      const result = await handleBashToolCall({}, { params: { command } }, () => {
        throw new Error('executed ' + command);
      });
      if (!result?.deny?.includes('release manager')) throw new Error(command);
    }
  });

  test('keeps previews, staging, verification and unrelated moves available', async () => {
    for (const command of [
      'release-management promote render --load load.json',
      'svn list https://example.org/dist/release/p',
      'svn mv docs/a docs/b',
      'gh release edit v1.2 --notes "do not run svn mv dev dist/release/p"',
      'gh release create v1.2-rc1 --draft',
      'gh release view 1.2',
      'aws s3 ls s3://bucket/rel/1.2/',
      'aws s3 mv s3://bucket/1.2-rc2/ s3://bucket/1.2/ --recursive --dryrun',
      'aws s3 mv s3://bucket/tmp/ s3://bucket/archive/ --recursive',
      'echo "gh release edit v1.2 --draft=false"',
      'git status # svn mv a dist/release/p',
      'gh release create v1.2-rc1 --draft=t',
      "echo 'svn mv dist/dev/p dist/release/p `x`'",
    ]) {
      let calls = 0;
      const event = { command };
      const result = await handleBashToolCall({}, event, (e: unknown) => { calls++; return e; });
      if (calls !== 1 || result !== event) throw new Error(command);
    }
  });
});
