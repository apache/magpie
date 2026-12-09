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

const LOCK_NAME = '.apache-magpie.lock';

/**
 * Refuses a direct write of the committed `.apache-magpie.lock`.
 * The pin is updated by `/magpie-setup:setup reconcile`, which shows the
 * stamp diff and stages it; a hand-written lock bypasses that review.
 * The per-machine `.apache-magpie.local.lock` is not covered.
 */
export function evaluateLockWrite(filePath: unknown): { blocked: boolean; reason?: string } {
  if (typeof filePath !== 'string' || !filePath) return { blocked: false };
  const name = filePath.replace(/\\/g, '/').split('/').pop();
  if (name !== LOCK_NAME) return { blocked: false };
  return {
    blocked: true,
    reason:
      'agent-guard[lock-write]: refusing to write the committed .apache-magpie.lock directly. ' +
      'Update it through /magpie-setup:setup reconcile, which shows the stamp diff and stages it.',
  };
}
