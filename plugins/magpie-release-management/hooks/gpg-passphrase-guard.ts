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

const GPG = /(?:^|[\s;&|()`])(?:\S*\/)?gpg2?(?:\s|$)/;
const PASSPHRASE_FLAG = /(?:^|\s)--passphrase(?:-file|-fd)?(?:=|\s|$)/;
const PASSPHRASE_ENV = /\$(?:GPG_PASSPHRASE|\{GPG_PASSPHRASE\})/;

/**
 * Refuses a gpg invocation that carries the signing passphrase, whether as
 * `--passphrase`, `--passphrase-file`, `--passphrase-fd`, or `$GPG_PASSPHRASE`.
 * Letting gpg prompt on the operator's terminal is the only path that keeps
 * the key out of the agent's reach (release-management skill, Golden rule 2).
 */
export function evaluateGpgCommand(command: unknown): { blocked: boolean; reason?: string } {
  if (typeof command !== 'string' || !command.trim()) return { blocked: false };
  if (!GPG.test(command)) return { blocked: false };
  if (!PASSPHRASE_FLAG.test(command) && !PASSPHRASE_ENV.test(command)) return { blocked: false };
  return {
    blocked: true,
    reason:
      'magpie-release-management: refusing a gpg command that carries a passphrase ' +
      '(--passphrase*, $GPG_PASSPHRASE). Let gpg prompt on the terminal; the agent never ' +
      'handles the signing key.',
  };
}
