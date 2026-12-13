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

// Prefixes that run the command after them: skipped to find the command itself.
const WRAPPERS = /^(?:command|env|sudo|exec|nice|nohup|time|timeout|stdbuf|if|then|else|do|!|\{)$/;
// A wrapper's options that take the next word as their value.
const VALUE_OPTIONS: Record<string, RegExp> = {
  sudo: /^(?:-[ugCghpUrtDR]|--(?:user|group|other-user|close-from|host|prompt|role|type|chdir|chroot))$/,
  env: /^(?:-[uCS]|--(?:unset|chdir|split-string))$/,
  nice: /^(?:-n|--adjustment)$/,
  timeout: /^(?:-[sk]|--(?:signal|kill-after))$/,
  stdbuf: /^-[ioe]$/,
};

// The command string of `bash -c '...'`, wherever `-c` sits among the shell's options.
function shellScript(args: string[]): string | undefined {
  let k = 0;
  let script = false;
  while (k < args.length) {
    const arg = args[k]!;
    if (arg === '--') {
      k++;
      break;
    }
    if (!/^[-+]./.test(arg)) break;
    if (/^-[A-Za-z]*c[A-Za-z]*$/.test(arg)) script = true;
    k += /^(?:[-+][oO]|--(?:rcfile|init-file))$/.test(arg) ? 2 : 1;
  }
  return script ? args[k] : undefined;
}

// Inspect literal commands only. Never run the shell or expand variables, aliases
// or project-defined scripts. Keep quoted arguments (including messages) intact.
export function shellCommands(input: string, depth = 0): [string, ...string[]][] {
  const commands: [string, ...string[]][] = [];
  let words: string[] = [];
  let word = '';
  let quote = '';
  const substitutions: { words: string[]; word: string; quote: string; close: string }[] = [];
  const endWord = () => {
    if (word) words.push(word);
    word = '';
  };
  const endCommand = () => {
    endWord();
    let i = 0;
    let wrapper = '';
    let duration = false;
    while (i < words.length) {
      const token = words[i]!;
      const name = token.split('/').pop()!;
      if (/^\w+=/.test(token)) {
        i++;
      } else if (i && token.startsWith('-')) {
        i += VALUE_OPTIONS[wrapper]?.test(token) ? 2 : 1;
      } else if (WRAPPERS.test(name)) {
        wrapper = name;
        duration = name === 'timeout';
        i++;
      } else if (duration) {
        // `timeout` takes a duration before the command it runs.
        duration = false;
        i++;
      } else {
        const args = words.slice(i + 1);
        const script = depth < 3 && /^(?:bash|sh|zsh|dash)$/.test(name) ? shellScript(args) : undefined;
        if (script) {
          commands.push(...shellCommands(script, depth + 1));
        } else {
          commands.push([name, ...args]);
        }
        break;
      }
    }
    words = [];
  };
  const openSubstitution = (close: string) => {
    substitutions.push({ words, word, quote, close });
    words = [];
    word = quote = '';
  };
  const closes = (c: string) => !quote && (c === ')' || c === '\x60') && substitutions.at(-1)?.close === c;

  const text = input.replace(/\\\r?\n/g, '');
  for (let i = 0; i < text.length; i++) {
    const c = text.charAt(i);
    if (c === '\\' && quote !== "'" && i + 1 < text.length) {
      word += text[++i];
    } else if (quote !== "'" && c === '$' && text[i + 1] === '(') {
      // A command substitution runs even inside a double-quoted argument.
      openSubstitution(')');
      i++;
    } else if (quote === '"' && c === '\x60') {
      // So does a backtick substitution.
      openSubstitution('\x60');
    } else if (closes(c)) {
      endCommand();
      ({ words, word, quote } = substitutions.pop()!);
    } else if (quote) {
      if (c === quote) quote = '';
      else word += c;
    } else if (c === '"' || c === "'") {
      quote = c;
    } else if (c === '#' && !word) {
      while (i + 1 < text.length && text[i + 1] !== '\n') i++;
    } else if (/[;&|()\n\x60]/.test(c)) {
      endCommand();
    } else if (/\s/.test(c)) {
      endWord();
    } else if (c === '>' || c === '<') {
      endWord();
      words.push(c);
    } else {
      word += c;
    }
  }
  endCommand();
  return commands;
}
