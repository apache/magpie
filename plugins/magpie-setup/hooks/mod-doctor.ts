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

import { executeMagpiePythonCommand, type ProcessRunner } from './status-command.js';

/**
 * Executes inspect_mods.py through the plugin's own launcher
 * (`/bin/sh <plugin>/launcher/magpie-python`), the Python 3.14 every Magpie tool runs on.
 */
export async function executeMagpieModDoctor(
  runProcess: ProcessRunner,
  launcherPath: string,
  scriptPath: string,
  workspaceDir: string,
  rawArgs?: string
): Promise<{ text: string }> {
  return executeMagpiePythonCommand(runProcess, launcherPath, scriptPath, workspaceDir, rawArgs, {
    scriptLabel: 'deterministic mod inspector (`inspect_mods.py`)',
    fallbackHint:
      'The inspector runs on Python 3.14 through the plugin\'s `launcher/magpie-python` launcher: run `uv python install 3.14` if the error names no interpreter, or invoke `/magpie-setup:isolated-setup-verify`.',
  });
}

export default executeMagpieModDoctor;
