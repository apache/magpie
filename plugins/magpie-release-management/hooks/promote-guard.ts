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

import { shellCommands } from './shell-commands.js';

const RELEASE = /(?:^|\/)dist\/release(?:\/|$)/;
const CANDIDATE = /(?:^|\/)(?:\d+(?:\.\d+)+|\d{4}-\d{2}-\d{2})(?:-incubating)?-rc\d+(?:\/|$)/;

// Match the concrete hand-off recipes in release_management/promote/render.py.
// This hook runs for the whole session, including unrelated repository work.
function publishes([tool, ...args]: string[]): boolean {
  if (tool === 'svn' || tool === 'svnmucc') {
    const move = args.some(arg => /^(?:mv|move|rename|ren|cp|copy)$/.test(arg));
    if (move && args.some(arg => CANDIDATE.test(arg))) return true;
    return args.some(arg => RELEASE.test(arg)) &&
      (move || args.some(arg => /^(?:import|put|mkdir|commit|ci|rm|delete|del)$/.test(arg)));
  }
  if (tool === 'gh') {
    const release = args.indexOf('release');
    if (release < 0) return false;
    const action = args[release + 1];
    // gh reads a boolean flag's value with Go's strconv.ParseBool: `t`, `1`, `f`, `0` and
    // the capitalised spellings count too.
    if (action === 'create') return !args.some(arg => /^--(?:draft|prerelease)(?:=(?:true|t|1))?$/i.test(arg));
    return action === 'edit' && args.some((arg, i) =>
      /^--(?:draft|prerelease)=(?:false|f|0)$/i.test(arg) ||
      (/^--(?:draft|prerelease)$/.test(arg) && args[i + 1] === 'false')
    );
  }
  if (tool === 'aws') {
    const s3 = args.indexOf('s3');
    if (s3 < 0 || args.includes('--dryrun') || !['mv', 'cp', 'sync'].includes(args[s3 + 1] ?? '')) {
      return false;
    }
    const [from, to] = args.slice(s3 + 2).filter(arg => arg.startsWith('s3://'));
    return !!from && !!to && (CANDIDATE.test(from) || RELEASE.test(to));
  }
  return tool === 'atr' && args[0] === 'release' && args[1] === 'finish';
}

export function promotionDenial(command: string): string | undefined {
  if (shellCommands(command).some(publishes)) {
    return 'magpie-release-management: only the release manager may publish a release. ' +
      'Show the promotion command for them to run in their own terminal.';
  }
}
