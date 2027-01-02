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

export default [
  {
    "name": "a framework PR may name the framework identifiers",
    "command": "gh pr create --repo apache/magpie --title \"fix(security-cve-allocate): grant rollup-amend-latest\" --body \"Touches generate-cve-json\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a framework PR may use the bare record word",
    "command": "gh pr create --repo apache/magpie --title \"fix(issue-sync): read CVE state\" --body \"CVEs with no record are skipped\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a framework PR whose target an environment variable could steer still blocks the bare record word",
    "command": "gh pr create --repo apache/magpie --title \"fix(issue-sync): read CVE state\" --body \"CVEs with no record are skipped\"",
    "env": {
      "GH_HOST": "example.com"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE"
      ]
    }
  },
  {
    "name": "a framework PR after a segment that may change the environment still blocks the bare record word",
    "command": "export GH_HOST=example.com; gh pr create --repo apache/magpie --title \"fix(issue-sync): read CVE state\" --body \"x\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE"
      ]
    }
  },
  {
    "name": "an adopter PR still blocks the bare record word",
    "command": "gh pr create -R apache/airflow --title \"Read CVE state\" --body \"CVEs with no record are skipped\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "exactTerms": [
        "CVE"
      ]
    }
  },
  {
    "name": "a framework PR still blocks ids",
    "command": "gh pr create --repo apache/magpie --title \"cve-allocate: handle CVE-2026-12345\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "an adopter PR naming a framework skill still blocks",
    "command": "gh pr create -R apache/airflow --title \"Follow-up from security-cve-allocate run\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE"
      ]
    }
  },
  {
    "name": "a framework PR may name security-family skills, tools and files",
    "command": "gh pr create --repo apache/magpie --title \"fix(dependency-vulnerability-audit): read the lock\" --body \"Touches plugins/magpie-security/skills/issue-sync/github-advisory.md, tools/cve-tool-vulnogram and advisory-view\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a framework PR still blocks a CVE id glued to a framework name",
    "command": "gh pr create --repo apache/magpie --title \"generate-cve-json CVE-2026-12345\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "a framework PR still blocks security-fix framing and prose terms [1: cve-tool: security fix for the parser]",
    "command": "gh pr create --repo apache/magpie --title \"cve-tool: security fix for the parser\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a framework PR still blocks security-fix framing and prose terms [2: github-advisory.md: describe the vulnerability]",
    "command": "gh pr create --repo apache/magpie --title \"github-advisory.md: describe the vulnerability\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a framework PR still blocks security-fix framing and prose terms [3: dependency-vulnerability-audit: path traversal in the reader]",
    "command": "gh pr create --repo apache/magpie --title \"dependency-vulnerability-audit: path traversal in the reader\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a framework PR still blocks security-fix framing and prose terms [4: generate-cve-json: CVE advisory wording]",
    "command": "gh pr create --repo apache/magpie --title \"generate-cve-json: CVE advisory wording\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a framework PR still blocks security-fix framing and prose terms [5: CVE wording: exploit the parser]",
    "command": "gh pr create --repo apache/magpie --title \"CVE wording: exploit the parser\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an adopter PR naming the security-family files still blocks",
    "command": "gh pr create -R apache/airflow --title \"Follow the github-advisory.md flow and dependency-vulnerability-audit\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "advisory",
        "vulnerability"
      ]
    }
  },
  {
    "name": "naming the framework in the text does not make the target the framework",
    "command": "git commit -m \"repo: apache/magpie --repo apache/magpie fix(security-cve-allocate)\"",
    "cwd": "/home/user/airflow",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/user/airflow/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE"
      ]
    }
  },
  {
    "name": "a magpie-like repo name does not count as the framework",
    "command": "gh issue create --repo someone/magpie --title \"cve-allocate is slow\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "framework identifiers rely only on a trustworthy repository context > a plain commit in a framework checkout may name the identifiers",
    "command": "git commit -m \"fix(cve-allocate): grant amend\"",
    "cwd": "/home/user/magpie",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n",
      "/home/user/magpie/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie.git\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "framework identifiers rely only on a trustworthy repository context > a plain commit in a framework checkout still blocks a CVE id",
    "command": "git commit -m \"fix(cve-tool): handle CVE-2026-12345\"",
    "cwd": "/home/user/magpie",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n",
      "/home/user/magpie/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie.git\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "framework identifiers rely only on a trustworthy repository context > a redirected command does not count as the framework: GIT_DIR=/elsewhere/.git git commit -m \"fix(cve-allocate): grant amend\"",
    "command": "GIT_DIR=/elsewhere/.git git commit -m \"fix(cve-allocate): grant amend\"",
    "cwd": "/home/user/magpie",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n",
      "/home/user/magpie/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "framework identifiers rely only on a trustworthy repository context > a redirected command does not count as the framework: git --git-dir=/elsewhere/.git commit -m \"fix(cve-allocate): grant amend\"",
    "command": "git --git-dir=/elsewhere/.git commit -m \"fix(cve-allocate): grant amend\"",
    "cwd": "/home/user/magpie",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n",
      "/home/user/magpie/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "framework identifiers rely only on a trustworthy repository context > a redirected command does not count as the framework: git --work-tree=/elsewhere commit -m \"fix(cve-allocate): grant amend\"",
    "command": "git --work-tree=/elsewhere commit -m \"fix(cve-allocate): grant amend\"",
    "cwd": "/home/user/magpie",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n",
      "/home/user/magpie/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "framework identifiers rely only on a trustworthy repository context > a redirected command does not count as the framework: cd /elsewhere && git commit -m \"fix(cve-allocate): grant amend\"",
    "command": "cd /elsewhere && git commit -m \"fix(cve-allocate): grant amend\"",
    "cwd": "/home/user/magpie",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "framework identifiers rely only on a trustworthy repository context > a redirected command does not count as the framework: bash -c 'git commit -m \"fix(cve-allocate): grant amend\"'",
    "command": "bash -c 'git commit -m \"fix(cve-allocate): grant amend\"'",
    "cwd": "/home/user/magpie",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `upstream_repo` | `apache/magpie` |\n",
      "/home/user/magpie/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "allows clean neutral commit",
    "command": "git commit -m \"Fix asset graph view\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false,
      "exactTerms": []
    }
  },
  {
    "name": "blocks git commit with attached -m\"...\" (no whitespace)",
    "command": "git commit -m\"Fix CVE-2026-5555\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "blocks git commit with attached -am\"...\" flag",
    "command": "git commit -am\"Prevent critical SSRF bug\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "SSRF"
      ]
    }
  },
  {
    "name": "blocks git tag with forbidden terms in annotated message",
    "command": "git tag -a v1.0.0 -m \"Release with CVE-2026-1111 fix\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "blocks gh pr edit containing forbidden terms",
    "command": "gh pr edit 50 -R apache/airflow --title \"Fix CVE-2026-9999\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "blocks gh pr review containing forbidden terms",
    "command": "gh pr review 50 -R apache/airflow --body \"Looks good, fixes the SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "SSRF"
      ]
    }
  },
  {
    "name": "blocks gh issue comment containing forbidden terms",
    "command": "gh issue comment 50 -R apache/airflow -b \"Confirmed auth-bypass vulnerability\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "auth bypass",
        "vulnerability"
      ]
    }
  },
  {
    "name": "blocks gh api comment creation with forbidden terms",
    "command": "gh api repos/apache/airflow/issues/1/comments -f body=\"Fixed CVE-2026-1000\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "per-subcommand isolation: blocks leaking subcommand even if previous targets tracker",
    "command": "gh pr view 1 -R airflow-s/airflow-s; gh pr comment 2 -R apache/airflow -b \"Fixes CVE-2026-9999 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id",
        "SSRF"
      ]
    }
  },
  {
    "name": "newline separation: detects command separated by newline",
    "command": "git status\ngit commit -m \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "multi-command sequence: git commit clean && gh pr create leaking",
    "command": "git commit -m \"Neutral message\" && gh pr create -R apache/airflow -t \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "resolves file path relative to git -C directory",
    "command": "git -C /upstream commit -F msg.txt",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/upstream/msg.txt": "Neutral headline\n\nFixes critical SSRF vulnerability."
    },
    "expect": {
      "blocked": true,
      "terms": [
        "SSRF",
        "vulnerability"
      ]
    }
  },
  {
    "name": "blocks dynamic input pipelines when forbidden terms appear in command line",
    "command": "echo \"Fixes critical SSRF vulnerability\" | gh pr create -R apache/airflow -t \"Fix\" --body-file -",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "SSRF"
      ]
    }
  },
  {
    "name": "fails closed on indeterminate dynamic inputs (variables, command substitution, stdin, --fill) [1]",
    "command": "git commit -m \"$(cat /tmp/msg.txt)\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "fails closed on indeterminate dynamic inputs (variables, command substitution, stdin, --fill) [2]",
    "command": "cat msg.txt | git commit -F -",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "fails closed on indeterminate dynamic inputs (variables, command substitution, stdin, --fill) [3]",
    "command": "gh pr create -R apache/airflow --fill",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "fails closed on indeterminate dynamic inputs (variables, command substitution, stdin, --fill) [4]",
    "command": "git commit -F <(echo test)",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "fails closed on a variable in the message",
    "command": "git commit -m \"$COMMIT_MSG\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "handles git commit --amend: blocks indeterminate reuse; allows clean explicit message [1]",
    "command": "git commit --amend",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "handles git commit --amend: blocks indeterminate reuse; allows clean explicit message [2]",
    "command": "git commit --amend --no-edit",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "handles git commit --amend: blocks indeterminate reuse; allows clean explicit message [3]",
    "command": "git commit --amend -m \"Update asset graph view\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "handles git commit --amend: blocks indeterminate reuse; allows clean explicit message [4]",
    "command": "git commit --amend -m \"Fix CVE-2026-9999 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id",
        "SSRF"
      ]
    }
  },
  {
    "name": "allows commands explicitly targeting the private security tracker",
    "command": "gh pr comment 45 -R airflow-s/airflow-s -b \"Confirmed SSRF fix for CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > plain tracker and unrelated-repository commands still pass [1]",
    "command": "gh issue comment 5 -R airflow-s/airflow-s -b \"CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > plain tracker and unrelated-repository commands still pass [2]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > plain tracker and unrelated-repository commands still pass [3]",
    "command": "gh pr create --repo=airflow-s/airflow-s -H fix -B main --label bug --draft -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > plain tracker and unrelated-repository commands still pass [4]",
    "command": "gh pr create --repo apache/airflow-site -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > plain tracker and unrelated-repository commands still pass [5]",
    "command": "gh issue create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > plain tracker and unrelated-repository commands still pass [6]",
    "command": "gh -R airflow-s/airflow-s pr create -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > plain tracker and unrelated-repository commands still pass [7]",
    "command": "gh pr -R airflow-s/airflow-s create -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a verb hidden behind another flag is still a public surface [1]",
    "command": "gh pr -R apache/airflow --body \"CVE-2026-1234\" comment 7",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a verb hidden behind another flag is still a public surface [2]",
    "command": "gh issue --title x -R airflow-s/airflow-s create -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a verb hidden behind another flag is still a public surface [3]",
    "command": "gh --hostname x pr create -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [1]",
    "command": "gh pr review -R airflow-s/airflow-s -a https://github.com/apache/airflow/pull/7 -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [2]",
    "command": "gh pr comment https://github.com/apache/airflow/pull/7 -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [3: -r]",
    "command": "gh pr create -r -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [4: -r]",
    "command": "gh issue create -R someone/docs -r x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [5: -a]",
    "command": "gh pr create -a -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [6: -a]",
    "command": "gh issue create -R someone/docs -a x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [7: -c]",
    "command": "gh pr create -c -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [8: -c]",
    "command": "gh issue create -R someone/docs -c x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [9: -s]",
    "command": "gh pr create -s -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [10: -s]",
    "command": "gh issue create -R someone/docs -s x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [11: -m]",
    "command": "gh pr create -m -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [12: -m]",
    "command": "gh issue create -R someone/docs -m x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [13: -p]",
    "command": "gh pr create -p -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [14: -p]",
    "command": "gh issue create -R someone/docs -p x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [15: -f]",
    "command": "gh pr create -f -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [16: -f]",
    "command": "gh issue create -R someone/docs -f x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [17: -l]",
    "command": "gh pr create -l -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [18: -l]",
    "command": "gh issue create -R someone/docs -l x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [19: -d]",
    "command": "gh pr create -d -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [20: -d]",
    "command": "gh issue create -R someone/docs -d x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [21: --some-new-flag]",
    "command": "gh pr create --some-new-flag -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a target behind an ambiguous flag or a public PR URL is not trusted [22: --some-new-flag]",
    "command": "gh issue create -R someone/docs --some-new-flag x -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [1]",
    "command": "gh issue develop -R airflow-s/airflow-s -l -R apache/airflow -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [2]",
    "command": "gh -R airflow-s/airflow-s pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [3]",
    "command": "gh pr create -dR airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [4]",
    "command": "gh pr create -R airflow-s/airflow-s -- -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [5]",
    "command": "gh pr create -R airflow-s/airflow-s -t $'Fix CVE-2026-1234' -b x",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [6]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234 `id`\" -b x",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [7]",
    "command": "gh pr create -R airflow-s/airflow-s -t Fix-CVE-2026-1234-[x] -b x",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [8]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234 $HOME\" -b x",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a second repository flag, grouped short flags, `--` and shell quoting are not simple [9]",
    "command": "gh pr create -R airflow-s/airflow-s -t $\"Fix CVE-2026-1234\" -b x",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a brace-expanded repository is dynamic input, before any skip [1]",
    "command": "gh pr create --repo=apache/{magpie,airflow} -t \"CVE-2026-1234\" -b x",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a brace-expanded repository is dynamic input, before any skip [2]",
    "command": "gh pr create --repo=someone/{docs,site} -t \"Fix CVE-2026-1234\" -b x",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [1: GH_HOST=x]",
    "command": "GH_HOST=x gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [2: GH_HOST=x]",
    "command": "GH_HOST=x gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [3: GH_CONFIG_DIR=/tmp/x]",
    "command": "GH_CONFIG_DIR=/tmp/x gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [4: GH_CONFIG_DIR=/tmp/x]",
    "command": "GH_CONFIG_DIR=/tmp/x gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [5: GH_ENTERPRISE_TOKEN=x]",
    "command": "GH_ENTERPRISE_TOKEN=x gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [6: GH_ENTERPRISE_TOKEN=x]",
    "command": "GH_ENTERPRISE_TOKEN=x gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [7: GITHUB_ENTERPRISE_TOKEN=x]",
    "command": "GITHUB_ENTERPRISE_TOKEN=x gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [8: GITHUB_ENTERPRISE_TOKEN=x]",
    "command": "GITHUB_ENTERPRISE_TOKEN=x gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [9: HOME=/tmp/x]",
    "command": "HOME=/tmp/x gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [10: HOME=/tmp/x]",
    "command": "HOME=/tmp/x gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [11: XDG_CONFIG_HOME=/tmp/x]",
    "command": "XDG_CONFIG_HOME=/tmp/x gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [12: XDG_CONFIG_HOME=/tmp/x]",
    "command": "XDG_CONFIG_HOME=/tmp/x gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [13: env GH_HOST=x]",
    "command": "env GH_HOST=x gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [14: env GH_HOST=x]",
    "command": "env GH_HOST=x gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [15: GH_HOST]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "env": {
      "GH_HOST": "x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [16: GH_CONFIG_DIR]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "env": {
      "GH_CONFIG_DIR": "x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [17: GH_ENTERPRISE_TOKEN]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "env": {
      "GH_ENTERPRISE_TOKEN": "x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [18: GITHUB_ENTERPRISE_TOKEN]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "env": {
      "GITHUB_ENTERPRISE_TOKEN": "x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [19: XDG_CONFIG_HOME]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "env": {
      "XDG_CONFIG_HOME": "x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [20]",
    "command": "gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [21: export GH_HOST=x;]",
    "command": "export GH_HOST=x; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [22: export GH_HOST=x;]",
    "command": "export GH_HOST=x; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [23: GH_CONFIG_DIR=/tmp/x;]",
    "command": "GH_CONFIG_DIR=/tmp/x; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [24: GH_CONFIG_DIR=/tmp/x;]",
    "command": "GH_CONFIG_DIR=/tmp/x; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [25: eval true;]",
    "command": "eval true; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [26: eval true;]",
    "command": "eval true; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [27: source ./env.sh;]",
    "command": "source ./env.sh; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [28: source ./env.sh;]",
    "command": "source ./env.sh; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [29: false && cd /x;]",
    "command": "false && cd /x; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > gh context variables, set or inherited, and earlier env-changing segments remove trust [30: false && cd /x;]",
    "command": "false && cd /x; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > quoted ? [x] {} keep a tracker command simple [1]",
    "command": "gh issue comment 5 -R airflow-s/airflow-s -b \"CVE-2026-1234: see [x] done? {ok}\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > quoted ? [x] {} keep a tracker command simple [2]",
    "command": "gh issue comment 5 -R airflow-s/airflow-s -b 'CVE-2026-1234: see [x] done? {a,b} $HOME'",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a positional holding / together with a repository flag is not simple [1: https://github.com/airflow-s/airflow-s/pull/7]",
    "command": "gh pr comment https://github.com/airflow-s/airflow-s/pull/7 -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a positional holding / together with a repository flag is not simple [2: https://github.com/apache/airflow/pull/7/]",
    "command": "gh pr comment https://github.com/apache/airflow/pull/7/ -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a positional holding / together with a repository flag is not simple [3: https://ghe.example.com/apache/airflow/pull/7]",
    "command": "gh pr comment https://ghe.example.com/apache/airflow/pull/7 -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a positional holding / together with a repository flag is not simple [4: http://github.com/apache/airflow/pull/7?x=1#y]",
    "command": "gh pr comment http://github.com/apache/airflow/pull/7?x=1#y -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a positional holding / together with a repository flag is not simple [5: apache/airflow#7]",
    "command": "gh pr comment apache/airflow#7 -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a positional holding / together with a repository flag is not simple [6: apache/airflow]",
    "command": "gh pr comment apache/airflow -R airflow-s/airflow-s -b \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > release create scans the real tag after a repository flag [1]",
    "command": "gh release -R apache/airflow create v1-CVE-2026-1234 --notes normal",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > release create scans the real tag after a repository flag [2]",
    "command": "gh release create -R apache/airflow v1-CVE-2026-1234 --notes normal",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > release create scans the real tag after a repository flag [3]",
    "command": "gh release create --repo apache/airflow v1 dist/CVE-2026-1234.zip --notes normal",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [1]",
    "command": "gh gist create notes.md",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n",
      "/w/notes.md": "Fix CVE-2026-1234"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [2]",
    "command": "gh gist create -d desc notes.md",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n",
      "/w/notes.md": "Fix CVE-2026-1234"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [3]",
    "command": "gh release edit v1 -F/tmp/x",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n",
      "/tmp/x": "Fix CVE-2026-1234"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [4]",
    "command": "gh release edit v1 -F=/tmp/x",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n",
      "/tmp/x": "Fix CVE-2026-1234"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [5]",
    "command": "gh release edit v1 --notes-file=/tmp/x",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n",
      "/tmp/x": "Fix CVE-2026-1234"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [6]",
    "command": "gh pr --body-file /tmp/x -R airflow-s/airflow-s comment 7",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n",
      "/tmp/x": "Fix CVE-2026-1234"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [7]",
    "command": "gh release edit v1 -F/tmp/missing",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [8]",
    "command": "gh gist create notes-missing.md",
    "cwd": "/w",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > the scan-whole fallback reads files in every spelling [9]",
    "command": "gh gist create -",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [1: declare -x GH_HOST=x;]",
    "command": "declare -x GH_HOST=x; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [2: declare -x GH_HOST=x;]",
    "command": "declare -x GH_HOST=x; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [3: typeset -x GH_HOST=x;]",
    "command": "typeset -x GH_HOST=x; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [4: typeset -x GH_HOST=x;]",
    "command": "typeset -x GH_HOST=x; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [5: set -a;]",
    "command": "set -a; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [6: set -a;]",
    "command": "set -a; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [7: read GH_HOST < f;]",
    "command": "read GH_HOST < f; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [8: read GH_HOST < f;]",
    "command": "read GH_HOST < f; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [9: printf -v GH_HOST x;]",
    "command": "printf -v GH_HOST x; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [10: printf -v GH_HOST x;]",
    "command": "printf -v GH_HOST x; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [11: alias gh=echo;]",
    "command": "alias gh=echo; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [12: alias gh=echo;]",
    "command": "alias gh=echo; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [13: unset GH_CONFIG_DIR;]",
    "command": "unset GH_CONFIG_DIR; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [14: unset GH_CONFIG_DIR;]",
    "command": "unset GH_CONFIG_DIR; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [15: PATH=/tmp/bin;]",
    "command": "PATH=/tmp/bin; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [16: PATH=/tmp/bin;]",
    "command": "PATH=/tmp/bin; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [17: gh() { :; };]",
    "command": "gh() { :; }; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [18: gh() { :; };]",
    "command": "gh() { :; }; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [19: function gh { :; };]",
    "command": "function gh { :; }; gh pr create -R airflow-s/airflow-s -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > declare, typeset, set, read, printf -v, alias, unset, PATH= and function definitions are env-changing [20: function gh { :; };]",
    "command": "function gh { :; }; gh pr create -R someone/docs -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [1: https://github.com/airflow-s/airflow-s/pull/7/]",
    "command": "gh pr comment https://github.com/airflow-s/airflow-s/pull/7/ -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [2: https://github.com/airflow-s/airflow-s/pull/7/]",
    "command": "gh pr comment https://github.com/airflow-s/airflow-s/pull/7/ -b \"CVE-2026-1234\"",
    "cwd": "/work/docs",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/docs/.git/config": "[remote \"origin\"]\n\turl = https://github.com/someone/docs.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /nowhere": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /nowhere": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [3: https://ghe.example.com/apache/airflow/pull/7]",
    "command": "gh pr comment https://ghe.example.com/apache/airflow/pull/7 -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [4: https://ghe.example.com/apache/airflow/pull/7]",
    "command": "gh pr comment https://ghe.example.com/apache/airflow/pull/7 -b \"CVE-2026-1234\"",
    "cwd": "/work/docs",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/docs/.git/config": "[remote \"origin\"]\n\turl = https://github.com/someone/docs.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /nowhere": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /nowhere": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [5: http://github.com/airflow-s/airflow-s/pull/7?x=1]",
    "command": "gh pr comment http://github.com/airflow-s/airflow-s/pull/7?x=1 -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [6: http://github.com/airflow-s/airflow-s/pull/7?x=1]",
    "command": "gh pr comment http://github.com/airflow-s/airflow-s/pull/7?x=1 -b \"CVE-2026-1234\"",
    "cwd": "/work/docs",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/docs/.git/config": "[remote \"origin\"]\n\turl = https://github.com/someone/docs.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /nowhere": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /nowhere": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [7: apache/airflow#7]",
    "command": "gh pr comment apache/airflow#7 -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [8: apache/airflow#7]",
    "command": "gh pr comment apache/airflow#7 -b \"CVE-2026-1234\"",
    "cwd": "/work/docs",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/docs/.git/config": "[remote \"origin\"]\n\turl = https://github.com/someone/docs.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /nowhere": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /nowhere": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [9: airflow-s/airflow-s#7]",
    "command": "gh pr comment airflow-s/airflow-s#7 -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [10: airflow-s/airflow-s#7]",
    "command": "gh pr comment airflow-s/airflow-s#7 -b \"CVE-2026-1234\"",
    "cwd": "/work/docs",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/docs/.git/config": "[remote \"origin\"]\n\turl = https://github.com/someone/docs.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /nowhere": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /nowhere": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [11]",
    "command": "gh pr comment https://github.com/apache/airflow/pull/7 -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [12]",
    "command": "gh pr comment https://github.com/airflow-s/airflow-s/pull/7 -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [13]",
    "command": "gh pr comment https://github.com/airflow-s/airflow-s/pull/7 -b \"CVE-2026-1234\"",
    "cwd": "/work/docs",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/docs/.git/config": "[remote \"origin\"]\n\turl = https://github.com/someone/docs.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /nowhere": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /nowhere": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [14]",
    "command": "gh pr comment 7 -b \"CVE-2026-1234\"",
    "cwd": "/work/docs",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/docs/.git/config": "[remote \"origin\"]\n\turl = https://github.com/someone/docs.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /nowhere": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /nowhere": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > a selector positional is not simple even without a repository flag, also from the tracker checkout [15]",
    "command": "gh pr comment 7 -a x -b \"CVE-2026-1234\"",
    "cwd": "/work/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/work/tracker/.git/config": "[remote \"origin\"]\n\turl = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /work/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /work/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > --hostname makes a command not simple [1]",
    "command": "gh pr create -R airflow-s/airflow-s --hostname ghe.example.com -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "repository targeting: only a simple gh command is exempt or skipped > --hostname makes a command not simple [2]",
    "command": "gh pr create -R someone/docs --hostname=ghe.example.com -t \"Fix CVE-2026-1234\" -b \"notes\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [1: docsRes should not be blocked]",
    "command": "gh pr comment 45 -R apache/airflow-site -b \"Update CVE-2026-1234 advisory docs\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/apache/magpie --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [2: frameworkRes should not be blocked]",
    "command": "gh pr comment 1 -R apache/magpie -b \"fix(generate-cve-json): CVE parser\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/apache/magpie --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [3: upstreamRes should be blocked]",
    "command": "gh pr comment 45 -R apache/airflow -b \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/apache/magpie --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [4: resPrivate should be blocked]",
    "command": "gh pr comment 45 -R myorg/foo-private -b \"Fix SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `other-s/other-s` |\n| `upstream_repo` | `myorg/foo-private` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "SSRF"
      ]
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [5: customTrackerRes should not be blocked]",
    "command": "gh pr comment 1 -R apache/foo-security -b \"Investigating CVE-2026-9999\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/foo-security` |\n| `upstream_repo` | `apache/foo` |\n"
    },
    "lookups": {
      "gh api repos/apache/foo --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/foo\",null,null]\n",
      "gh api repos/apache/foo-security --jq .visibility": "private\n",
      "gh api repos/apache/foo-security/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/foo-security` |\n| `upstream_repo` | `apache/foo` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/foo-security` |\n| `upstream_repo` | `apache/foo` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [6: unconfiguredCleanRes should not be blocked]",
    "command": "git commit -m \"refactor(json): handle schema validation\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [7: unconfiguredLeakingRes should be blocked]",
    "command": "git commit -m \"fix(generate-cve-json): validate CVE schema\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [8: magpiePrRes should not be blocked]",
    "command": "gh pr create -R apache/magpie -t \"fix(generate-cve-json): fix vulnerability test\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/airflow-site --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow-site\",null,null]\n",
      "gh api repos/apache/magpie --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [9: unrelatedGitCwd should not be blocked]",
    "command": "git -C /home/user/magpie commit -m \"fix: CVE test\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/user/magpie/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/magpie --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie\",null,null]\n",
      "git remote -v @ /home/user/magpie": "r0\thttps://github.com/apache/magpie.git (fetch)\nr0\thttps://github.com/apache/magpie.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/user/magpie": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [10: upstreamGitCwd should be blocked]",
    "command": "git -C /home/user/airflow commit -m \"fix: CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/user/airflow/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/user/airflow": "r0\thttps://github.com/apache/airflow.git (fetch)\nr0\thttps://github.com/apache/airflow.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/user/airflow": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [11: forkGitCwd should be blocked]",
    "command": "git -C /home/user/fork commit -m \"Fix CVE-2026-1234 in fork\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/user/fork/.git/config": "[remote \"origin\"]\nurl = https://github.com/contributor/airflow.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/contributor/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"contributor/airflow\",null,null]\n",
      "git remote -v @ /home/user/fork": "r0\thttps://github.com/contributor/airflow.git (fetch)\nr0\thttps://github.com/contributor/airflow.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/user/fork": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [12: forkPrRes should be blocked]",
    "command": "gh pr create -R contributor/airflow -t \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "allows commands targeting other repositories (adopter docs, framework, etc.) and scopes strictly to upstream_repo [13: worktreeRes should be blocked]",
    "command": "git -C /home/user/worktree commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/user/main-repo/.git/worktrees/fix-branch/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n",
      "/home/user/worktree/.git": "gitdir: /home/user/main-repo/.git/worktrees/fix-branch\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/user/worktree": "r0\thttps://github.com/apache/airflow.git (fetch)\nr0\thttps://github.com/apache/airflow.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/user/worktree": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "tracks cd across sub-commands and blocks upstream leaks",
    "command": "cd /workspace/upstream && git commit -m \"Fix CVE-2026-9999\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/workspace/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "git -c config option does not collide with -C directory option",
    "command": "git -c user.name=bot commit -m \"Neutral message\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "handles escaped quotes in commit messages",
    "command": "git commit -m \"Refactor \\\"parser\\\" for CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "--repo inside a body cannot forge tracker exemption",
    "command": "gh pr create -R apache/airflow -b \"--repo airflow-s/airflow-s\" -t \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "escape hatch: cannot be bypassed from command-line injection [1]",
    "command": "MAGPIE_ALLOW_EMBARGO_TERMS=1 git commit -m \"CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "escape hatch: cannot be bypassed from command-line injection [2]",
    "command": "git commit -m \"CVE-2026-1234 --allow-embargo-terms\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "escape hatch: honored ONLY when set in environment by human",
    "command": "git commit -m \"Backport CVE-2026-1234\"",
    "env": {
      "MAGPIE_ALLOW_EMBARGO_TERMS": "1"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "extracts target repo from PR and issue URLs",
    "command": "gh pr edit https://github.com/apache/airflow/pull/1 --body \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      "../.apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../.apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".git/apache-magpie/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "inspects gh api --input and -F body=@file [1]",
    "command": "gh api repos/apache/airflow/issues/1/comments --input /path/to/payload.json",
    "files": {
      "../.apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../.apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".git/apache-magpie/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "/path/to/payload.json": "{\"body\": \"Fix CVE-2026-1234 SSRF\"}"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "inspects gh api --input and -F body=@file [2]",
    "command": "gh api repos/apache/airflow/issues/1/comments -F body=@msg.md",
    "files": {
      "../.apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../.apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".git/apache-magpie/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "msg.md": "Fix CVE-2026-1234 SSRF"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "inspects gh api graphql mutation for forbidden terms",
    "command": "gh api graphql -f query=\"mutation{addComment(input:{body:\\\"CVE-2026-1234 SSRF\\\"})}\"",
    "files": {
      "../.apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../.apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".git/apache-magpie/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "splits subcommands on single & separator",
    "command": "git -C ../airflow status & git -C ../airflow commit -m \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      "../.apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../.apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../airflow/.apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../airflow/.apache-magpie-local/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../airflow/.apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../airflow/.apache-magpie-overrides/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../airflow/.git/apache-magpie/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".git/apache-magpie/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "allows literal single-quoted $VAR like -m 'costs $HOME'",
    "command": "git commit -m 'costs $HOME'",
    "files": {
      "../.apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      "../.apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-local/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".apache-magpie-overrides/user.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n",
      ".git/apache-magpie/project.md": "\n| Key | Value |\n| tracker_repo | airflow-s/airflow-s |\n| upstream_repo | apache/airflow |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands in unrelated repository without Magpie config when remote is determined and message is neutral [1]",
    "command": "git commit -m \"fix(generate-json): tidy\"",
    "files": {
      ".git/config": "\n[remote \"origin\"]\n  url = https://github.com/third-party/utility-lib.git\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands in unrelated repository without Magpie config when remote is determined and message is neutral [2]",
    "command": "git commit -m \"fix(generate-cve-json): tidy\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "\n[remote \"origin\"]\n  url = https://github.com/third-party/utility-lib.git\n"
    },
    "lookups": {
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/magpie-tracker --jq .visibility": "private\n",
      "gh api repos/apache/magpie-tracker/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/third-party/utility-lib --jq [.full_name, .parent.full_name, .source.full_name]": "[\"third-party/utility-lib\",null,null]\n",
      "git remote -v @ (session directory)": "r0\thttps://github.com/third-party/utility-lib.git (fetch)\nr0\thttps://github.com/third-party/utility-lib.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows commands in unrelated repository without Magpie config when remote is determined and message is neutral [3: the local upstream_repo alone does not exempt]",
    "command": "git commit -m \"fix(generate-cve-json): tidy\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "\n[remote \"origin\"]\n  url = https://github.com/third-party/utility-lib.git\n"
    },
    "lookups": {
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/third-party/utility-lib --jq [.full_name, .parent.full_name, .source.full_name]": "[\"third-party/utility-lib\",null,null]\n",
      "git remote -v @ (session directory)": "r0\thttps://github.com/third-party/utility-lib.git (fetch)\nr0\thttps://github.com/third-party/utility-lib.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "identifies upstream clone from user.md environment.upstream_clone without project.md",
    "command": "git -C /home/dev/upstream-airflow commit -m \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      ".apache-magpie-overrides/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.apache-magpie-local/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.apache-magpie-overrides/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id",
        "SSRF"
      ]
    }
  },
  {
    "name": "never exempts gh api graphql mutations even when executed in tracker checkout",
    "command": "git -C /tracker status && gh api graphql -f query='mutation{addComment(input:{body:\"Fix SSRF\"})}'",
    "files": {
      ".git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ (session directory)": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "SSRF"
      ]
    }
  },
  {
    "name": "inspects custom field names in gh api graphql mutations",
    "command": "gh api graphql -f customVar='CVE-2026-9999 SSRF'",
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id",
        "SSRF"
      ]
    }
  },
  {
    "name": "inspects git commit --trailer [1]",
    "command": "git commit -m \"Clean message\" --trailer \"Fixes: CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "inspects git commit --trailer [2]",
    "command": "git commit -m \"Clean message\" --trailer=\"Fixes: SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "SSRF"
      ]
    }
  },
  {
    "name": "marks message reuse flags as dynamic input (-C, -c, --reuse-message, --fixup, --squash) [1: Expected -C HEAD to be blocked as dynamic input]",
    "command": "git commit -C HEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "marks message reuse flags as dynamic input (-C, -c, --reuse-message, --fixup, --squash) [2: Expected -c HEAD to be blocked as dynamic input]",
    "command": "git commit -c HEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "marks message reuse flags as dynamic input (-C, -c, --reuse-message, --fixup, --squash) [3: Expected --reuse-message=HEAD to be blocked as dynamic input]",
    "command": "git commit --reuse-message=HEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "marks message reuse flags as dynamic input (-C, -c, --reuse-message, --fixup, --squash) [4: Expected --reedit-message=HEAD to be blocked as dynamic input]",
    "command": "git commit --reedit-message=HEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "marks message reuse flags as dynamic input (-C, -c, --reuse-message, --fixup, --squash) [5: Expected --fixup=HEAD to be blocked as dynamic input]",
    "command": "git commit --fixup=HEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "marks message reuse flags as dynamic input (-C, -c, --reuse-message, --fixup, --squash) [6: Expected --squash=HEAD to be blocked as dynamic input]",
    "command": "git commit --squash=HEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "inspects clustered git tag flags like git tag -am",
    "command": "git tag -am \"Release CVE-2026-1234\" v1.0",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "isolates cd across pipeline separator so pipe does not leak directory context",
    "command": "cd ../tracker | gh pr comment 1 -R apache/airflow -b \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "marks same-command file redirection into message file as dynamic input",
    "command": "printf \"Fix CVE-2026-1234\" > msg.txt; gh pr comment 1 -R apache/airflow -F msg.txt",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "tracker URL in PR/issue comment body does not exempt upstream command",
    "command": "gh pr comment 1 -R apache/airflow -b \"Fix CVE-2026-1234, see https://github.com/airflow-s/airflow-s/issues/9\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "positional PR/issue URL still correctly sets target repo [1]",
    "command": "gh pr comment https://github.com/airflow-s/airflow-s/pull/9 -b \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "positional PR/issue URL still correctly sets target repo [2]",
    "command": "gh pr comment https://github.com/apache/airflow/pull/9 -b \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "GH_REPO= is ignored for git commands (git ignores GH_REPO)",
    "command": "GH_REPO=airflow-s/airflow-s git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "GH_REPO= does not exempt gh api graphql mutation",
    "command": "GH_REPO=airflow-s/airflow-s gh api graphql -f query='mutation{addComment(input:{subjectId:\"node123\",body:\"Fix CVE-2026-1234 SSRF\"})}'",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "gh api repos/{owner}/{repo}/... placeholders inherit cwd remote and do not bypass",
    "command": "gh api repos/{owner}/{repo}/issues/1/comments -f body=\"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "gh pr create -f and --fill-verbose are recognized as dynamic input [1: Expected -f to be blocked as dynamic input]",
    "command": "gh pr create -R apache/airflow -f",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "gh pr create -f and --fill-verbose are recognized as dynamic input [2: Expected --fill-verbose to be blocked as dynamic input]",
    "command": "gh pr create -R apache/airflow --fill-verbose",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "git commit attached reuse flags -CHEAD and -cHEAD are recognized as dynamic input [1: Expected -CHEAD to be blocked as dynamic input]",
    "command": "git commit -CHEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "git commit attached reuse flags -CHEAD and -cHEAD are recognized as dynamic input [2: Expected -cHEAD to be blocked as dynamic input]",
    "command": "git commit -cHEAD",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "gh api attached field forms -fbody=... and -Fbody=@file are parsed [1: Attached -fbody= must be inspected]",
    "command": "gh api repos/apache/airflow/issues/1/comments -fbody=\"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "gh api attached field forms -fbody=... and -Fbody=@file are parsed [2: Attached -Fbody=@file must read referenced file and block]",
    "command": "gh api repos/apache/airflow/issues/1/comments -Fbody=@cve_msg.txt",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "cve_msg.txt": "Fix CVE-2026-1234 SSRF"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "unwraps command wrappers and subshells (command, env, parentheses) [1]",
    "command": "( git commit -m \"Fix CVE-2026-1234\" )",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "unwraps command wrappers and subshells (command, env, parentheses) [2]",
    "command": "command git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "unwraps command wrappers and subshells (command, env, parentheses) [3]",
    "command": "command -p git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "unwraps command wrappers and subshells (command, env, parentheses) [4]",
    "command": "env FOO=bar git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "fails closed when git or gh is invoked via unknown wrapper (e.g. sudo git)",
    "command": "sudo git commit -m \"Neutral message\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "tracks cd across subshell parentheses and blocks leaking commit inside subshell",
    "command": "(cd /home/user/upstream && git commit -m \"Fix CVE-2026-1234\")",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      "/home/user/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "tracks cd across brace grouping { ... } and blocks leaking commit",
    "command": "{ cd /home/user/upstream; git commit -m \"Fix CVE-2026-1234\"; }",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      "/home/user/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "recognizes absolute and relative binary paths as git and gh commands [1]",
    "command": "/usr/bin/git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "recognizes absolute and relative binary paths as git and gh commands [2]",
    "command": "~/bin/gh pr comment 1 -R apache/airflow -b \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "recognizes absolute and relative binary paths as git and gh commands [3]",
    "command": "./git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "allows git and gh as plain arguments to non-wrapper commands [1]",
    "command": "grep git notes.md",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows git and gh as plain arguments to non-wrapper commands [2]",
    "command": "which gh",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows git and gh as plain arguments to non-wrapper commands [3]",
    "command": "brew upgrade gh",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows git and gh as plain arguments to non-wrapper commands [4]",
    "command": "cat git_guide.txt",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "fails closed on --git-dir and --work-tree redirection flags [1]",
    "command": "git --git-dir=/up/.git --work-tree=/up commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "fails closed on --git-dir and --work-tree redirection flags [2]",
    "command": "git --git-dir /up/.git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "fails closed on --git-dir and --work-tree redirection flags [3]",
    "command": "GIT_DIR=/up/.git git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "fails closed on --git-dir and --work-tree redirection flags [4]",
    "command": "GIT_WORK_TREE=/up git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "skips gh api option values before extracting target repository",
    "command": "gh api --input payloads/comment.json repos/apache/airflow/issues/1/comments",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git",
      "payloads/comment.json": "{\"body\":\"Fix CVE-2026-1234 vulnerability\"}"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "treats gh api graphql with --input as mutation and blocks on forbidden terms from tracker",
    "command": "gh api graphql --input query.json",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git",
      "query.json": "{\"query\":\"mutation { addComment(input: { body: \\\"Fix CVE-2026-1234\\\" }) { clientMutationId } }\"}"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ (session directory)": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "inspectDirectoryRemote handles quoted URLs, trailing slashes, and comments [1]",
    "command": "git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = \"https://github.com/apache/airflow.git\""
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "inspectDirectoryRemote handles quoted URLs, trailing slashes, and comments [2]",
    "command": "git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow/"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "inspectDirectoryRemote handles quoted URLs, trailing slashes, and comments [3]",
    "command": "git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git # primary remote"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "inspectDirectoryRemote returns determined: false for unparsable remote URLs",
    "command": "git commit -m \"Clean commit message\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n",
      ".git/config": "[remote \"origin\"]\nurl = invalid-remote-url-without-slug"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "fails closed when file read via -F was written earlier on the same line",
    "command": "cp private.md msg.md; gh pr comment 1 -R apache/airflow -F msg.md",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "allows safe read-only commands before file read on same line",
    "command": "echo \"Logging step\"; gh pr comment 1 -R apache/airflow -F msg.md",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git",
      "msg.md": "Safe functional fix description"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "fails closed when target repository is dynamic variable -R \"$REPO\"",
    "command": "gh pr comment 1 -R \"$REPO\" -b \"Neutral text\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "blocks forbidden terms even when target repo is dynamic -R \"$REPO\"",
    "command": "gh pr comment 1 -R \"$REPO\" -b \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "bare git commit in upstream clone with no project.md blocks on CVE using options.cwd",
    "command": "git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/home/dev/upstream-airflow",
    "files": {
      ".apache-magpie-local/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      ".apache-magpie-overrides/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.apache-magpie-local/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.apache-magpie-overrides/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "restores virtualCwd after subshell group (cd ...) so subsequent command is evaluated in upstream",
    "command": "(cd ../tracker && gh issue view 1); git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/home/dev/upstream-airflow",
    "files": {
      ".apache-magpie-local/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      ".apache-magpie-overrides/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.apache-magpie-local/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.apache-magpie-overrides/user.md": "\n| Key | Value |\n| environment.upstream_clone | /home/dev/upstream-airflow |\n",
      "/home/dev/upstream-airflow/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "preserves virtualCwd across brace group { cd ...; } so subsequent command runs in tracker",
    "command": "{ cd ../tracker; gh issue view 1; }; git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/home/dev/upstream-airflow",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      "/home/dev/tracker/.git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/tracker": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "treats line as wrapped when git appears after wrapper arguments (timeout 30 git)",
    "command": "timeout 30 git commit -m \"Neutral functional change\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "wrapped command"
      ]
    }
  },
  {
    "name": "treats line as wrapped when git appears after nice options (nice -n 10 git)",
    "command": "nice -n 10 git commit -m \"Neutral functional change\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "wrapped command"
      ]
    }
  },
  {
    "name": "treats line as wrapped when git appears after sudo flags (sudo -u dev git)",
    "command": "sudo -u dev git commit -m \"Neutral functional change\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "wrapped command"
      ]
    }
  },
  {
    "name": "treats line as wrapped when gh appears after timeout options (timeout 30 gh pr comment)",
    "command": "timeout 30 gh pr comment 1 -R apache/airflow -b \"Neutral comment\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "wrapped command"
      ]
    }
  },
  {
    "name": "inspects git commit following shell control prefix (if ... then git commit)",
    "command": "if true; then git commit -m \"Fix CVE-2026-1234\"; fi",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "inspects gh following shell loop prefix (for ... do gh pr comment)",
    "command": "for x in 1; do gh pr comment 1 -R apache/airflow -b \"Fix CVE-2026-1234\"; done",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "inspects git commit following negation prefix (! git commit)",
    "command": "! git commit -m \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "fails closed on bash -c invoking git",
    "command": "bash -c \"git commit -m \\\"Routine functional change\\\"\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "fails closed on eval invoking git",
    "command": "eval \"git commit -m \\\"Routine functional change\\\"\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "normalizes gh api leading slash (/repos/apache/airflow/...) and blocks on CVE",
    "command": "gh api /repos/apache/airflow/issues/1/comments -f body=\"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "normalizes gh api full URL (https://api.github.com/repos/apache/airflow/...) and blocks on CVE",
    "command": "gh api https://api.github.com/repos/apache/airflow/issues/1/comments -f body=\"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "scans, not exempts, literal gh api endpoint without owner/repo placeholders from tracker checkout",
    "command": "gh api /user -f note=\"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ (session directory)": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "allows neutral literal gh api endpoint without owner/repo placeholders",
    "command": "gh api /user -f note=\"Routine status update\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "does not misparse /orgs/... as target repository and blocks on CVE",
    "command": "gh api /orgs/apache/teams -f note=\"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "allows neutral /orgs/... endpoint call",
    "command": "gh api /orgs/apache/teams -f note=\"Routine team setup\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "scans non-body/title REST field (-f summary=...) and blocks on CVE",
    "command": "gh api repos/apache/airflow/issues -f summary=\"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "scans attached non-body/title REST field (-fnote=...) and blocks on CVE",
    "command": "gh api repos/apache/airflow/issues -fnote=\"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "consumes heredoc body with internal quote and checks subsequent file-reading command",
    "command": "cat > msg.md <<'EOF'\nIt doesn't matter\nEOF\ngh pr create -t ok --body-file msg.md -R apache/airflow",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "dynamic input"
      ]
    }
  },
  {
    "name": "consumes heredoc body with internal quote and evaluates subsequent git commit",
    "command": "cat > msg.md <<'EOF'\nIt doesn't matter\nEOF\ngit commit -m \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "consumes heredoc body with backslash-escaped delimiter <<\\EOF and evaluates subsequent git commit",
    "command": "cat > msg.md <<\\EOF\nIt doesn't matter\nEOF\ngit commit -m \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "fails closed on unclosed quote when git appears on command line",
    "command": "git commit -m \"Fix CVE-2026-1234",
    "expect": {
      "blocked": true,
      "terms": [
        "unclosed quote"
      ]
    }
  },
  {
    "name": "in unconfigured repository, gh command with neutral message passes term scan",
    "command": "gh pr comment 1 -R someone/other -b \"thanks\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "in unconfigured repository, gh command with CVE is blocked by term scan",
    "command": "gh pr comment 1 -R someone/other -b \"Fix CVE-2026-1234\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "allows non-public-surface git command using --git-dir (git --git-dir=.git status)",
    "command": "git --git-dir=.git status",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "allows neutral git commit using --git-dir",
    "command": "git --git-dir=.git commit -m \"Refactor parser utilities\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "blocks git commit using --git-dir when commit message contains forbidden term",
    "command": "git --git-dir=.git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/user/upstream` |\n",
      ".git/config": "[remote \"origin\"]\nurl = https://github.com/airflow-s/airflow-s.git"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "1. cd <upstream> || exit 1 updates virtualCwd and blocks CVE commit",
    "command": "cd /home/dev/upstream || exit 1; git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "1b. a cd that is a later pipeline stage does not move the shell into the tracker [1]",
    "command": "echo x | cd /tracker; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/tracker/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie-tracker\n"
    },
    "lookups": {
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/magpie-tracker --jq .visibility": "private\n",
      "gh api repos/apache/magpie-tracker --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie-tracker\",null,null]\n",
      "gh api repos/apache/magpie-tracker/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git remote -v @ /tracker": "r0\thttps://github.com/apache/magpie-tracker.git (fetch)\nr0\thttps://github.com/apache/magpie-tracker.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "1b. a cd that is a later pipeline stage does not move the shell into the tracker [2]",
    "command": "echo x | { true; cd /tracker; }; git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/tracker/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie-tracker\n"
    },
    "lookups": {
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/magpie-tracker --jq .visibility": "private\n",
      "gh api repos/apache/magpie-tracker --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie-tracker\",null,null]\n",
      "gh api repos/apache/magpie-tracker/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git remote -v @ /tracker": "r0\thttps://github.com/apache/magpie-tracker.git (fetch)\nr0\thttps://github.com/apache/magpie-tracker.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "1b. a cd that is a later pipeline stage does not move the shell into the tracker [3]",
    "command": "{ cd /tracker; true; } | cat; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/tracker/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie-tracker\n"
    },
    "lookups": {
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/magpie-tracker --jq .visibility": "private\n",
      "gh api repos/apache/magpie-tracker --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie-tracker\",null,null]\n",
      "gh api repos/apache/magpie-tracker/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git remote -v @ /tracker": "r0\thttps://github.com/apache/magpie-tracker.git (fetch)\nr0\thttps://github.com/apache/magpie-tracker.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "1b. a cd that is a later pipeline stage does not move the shell into the tracker [4]",
    "command": "{ cd /tracker; true; } & git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/tracker/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie-tracker\n"
    },
    "lookups": {
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/magpie-tracker --jq .visibility": "private\n",
      "gh api repos/apache/magpie-tracker --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie-tracker\",null,null]\n",
      "gh api repos/apache/magpie-tracker/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git remote -v @ /tracker": "r0\thttps://github.com/apache/magpie-tracker.git (fetch)\nr0\thttps://github.com/apache/magpie-tracker.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "2. gh api /v3/repos/... normalizes endpoint and blocks CVE comment",
    "command": "gh api /v3/repos/apache/airflow/issues/1/comments -f body=\"Fix CVE-2026-1234\"",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/tracker/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie-tracker\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "3. env -C <upstream> updates directory and blocks CVE commit",
    "command": "env -C /home/dev/upstream git commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. git merge -m with CVE is classified and blocked",
    "command": "git merge --no-ff feature/fix -m \"Merge security fix for CVE-2026-1234\"",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "5. git -C with .. path segments collapses and matches upstreamClonePath",
    "command": "git -C /home/dev/tracker/../upstream commit -m \"Fix CVE-2026-1234 SSRF\"",
    "cwd": "/home/dev/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "1. session root fallback bare commit runs term scan and blocks on CVE [3: Verified tracker cwd exempts commit]",
    "command": "git commit -m \"Fix CVE-2026-1111 in auth module\"",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/tracker/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/magpie-tracker.git\n"
    },
    "lookups": {
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "gh api repos/apache/magpie-tracker --jq .visibility": "private\n",
      "gh api repos/apache/magpie-tracker --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/magpie-tracker\",null,null]\n",
      "gh api repos/apache/magpie-tracker/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git remote -v @ /tracker": "r0\thttps://github.com/apache/magpie-tracker.git (fetch)\nr0\thttps://github.com/apache/magpie-tracker.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /tracker": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "2. missing upstreamRepo falls through to term scan on bare commit [1: Unknown upstream repo must fail closed to term scan]",
    "command": "git commit -m \"Fix CVE-2026-1234 vulnerability\"",
    "cwd": "/some-fork",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n",
      "/some-fork/.git/config": "[remote \"origin\"]\nurl = https://github.com/some-fork/airflow.git\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "2. missing upstreamRepo falls through to term scan on bare commit [2: Neutral commit must pass when upstream is unknown]",
    "command": "git commit -m \"Neutral refactor\"",
    "cwd": "/some-fork",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n",
      "/some-fork/.git/config": "[remote \"origin\"]\nurl = https://github.com/some-fork/airflow.git\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "3. pushd and builtin cd track directory changes across sequential operators [1: pushd must update virtual directory to upstream]",
    "command": "pushd /home/dev/upstream && git commit -m \"Fix CVE-2026-2222\"",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "3. pushd and builtin cd track directory changes across sequential operators [2: builtin cd must update virtual directory to upstream]",
    "command": "builtin cd /home/dev/upstream && git commit -m \"Fix CVE-2026-2222\"",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "3. pushd and builtin cd track directory changes across sequential operators [3: pushd should be safe read-only and allow neutral -F file read]",
    "command": "pushd /home/dev/upstream && git commit -F msg.txt",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n",
      "/home/dev/upstream/msg.txt": "Clean commit description"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [1: gh issue create must inspect title and body]",
    "command": "gh issue create -R apache/airflow -t \"Security vulnerability in webserver\" -b \"Details on CVE-2026-3333\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [2: gh issue edit must inspect body]",
    "command": "gh issue edit 42 -R apache/airflow -b \"Updated advisory for CVE-2026-3333\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [3: gh pr merge --subject must be inspected]",
    "command": "gh pr merge 101 -R apache/airflow --subject \"Merge CVE-2026-3333 security fix\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [4: gh pr merge --body must be inspected]",
    "command": "gh pr merge 101 -R apache/airflow --body \"Addresses CVE-2026-3333\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [5: gh release create --notes must be inspected]",
    "command": "gh release create v2.1.0 -R apache/airflow -t \"Release 2.1.0\" --notes \"Fixes CVE-2026-3333\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [6: gh release create tag name must be inspected]",
    "command": "gh release create v2.1.0-cve-2026-3333 -R apache/airflow --notes \"Clean notes\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [7: gh pr close --comment must be inspected]",
    "command": "gh pr close 101 -R apache/airflow --comment \"Closed in favor of CVE-2026-3333 patch\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [8: gh issue close -c must be inspected]",
    "command": "gh issue close 42 -R apache/airflow -c \"Resolved via CVE-2026-3333 fix\"",
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [9: Neutral gh issue create passes]",
    "command": "gh issue create -R apache/airflow -t \"Improve logging\" -b \"More debug logs\"",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [10: Neutral gh pr merge passes]",
    "command": "gh pr merge 101 -R apache/airflow --subject \"Clean feature merge\"",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "4. inspects gh write subcommands and blocks on forbidden terms [11: Neutral gh release create passes]",
    "command": "gh release create v2.1.0 -R apache/airflow -t \"Release 2.1.0\" -n \"Release notes\"",
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "5. env -C composes with git -C without overwriting directory context",
    "command": "env -C /home/dev/upstream git -C . commit -m \"Fix CVE-2026-4444\"",
    "cwd": "/tracker",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "8. scans git tag names and git merge branch refs for forbidden terms [1: Tag name containing CVE must be blocked]",
    "command": "git tag CVE-2026-5555-fix",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "8. scans git tag names and git merge branch refs for forbidden terms [2: Annotated tag with CVE in name must be blocked]",
    "command": "git tag -a CVE-2026-5555-fix -m \"Release\"",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "8. scans git tag names and git merge branch refs for forbidden terms [3: git merge with CVE branch ref must be blocked]",
    "command": "git merge cve-2026-5555-patch",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "8. scans git tag names and git merge branch refs for forbidden terms [4: Neutral tag must pass]",
    "command": "git tag v1.0.0",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "8. scans git tag names and git merge branch refs for forbidden terms [5: Neutral merge must pass]",
    "command": "git merge feature/new-dashboard",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "9. git commit -am with --amend is not falsely flagged as dynamic reuse [1: -am with --amend provides explicit message and must pass]",
    "command": "git commit -am \"Neutral amend message\" --amend",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "9. git commit -am with --amend is not falsely flagged as dynamic reuse [2: -am with CVE must be blocked]",
    "command": "git commit -am \"Fix CVE-2026-6666\" --amend",
    "cwd": "/home/dev/upstream",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-tracker` |\n| `upstream_repo` | `apache/airflow` |\n| `upstream_clone` | `/home/dev/upstream` |\n",
      "/home/dev/upstream/.git/config": "[remote \"origin\"]\nurl = https://github.com/apache/airflow.git\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [1]",
    "command": "export GIT_DIR=../u/.git && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [2]",
    "command": "GIT_WORK_TREE=x; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [3]",
    "command": "declare -x GIT_DIR=../u/.git && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [4]",
    "command": "typeset -x GIT_COMMON_DIR=../u/.git; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [5]",
    "command": "readonly GIT_INDEX_FILE=../u/.git/index && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [6]",
    "command": "local GIT_OBJECT_DIRECTORY=../u/.git/objects; git tag -a v1 -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [7]",
    "command": "GIT_DIR=../u/.git; export GIT_DIR; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [8]",
    "command": "export FOO=1 GIT_NAMESPACE=x && git merge topic -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [9]",
    "command": "builtin export GIT_DIR=../u/.git; git tag -a v1 -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [10]",
    "command": "command export GIT_DIR=../u/.git; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [11]",
    "command": "GIT_DIR+=x; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [12]",
    "command": "GIT_DIR=../u/.git ls && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [13]",
    "command": "eval \"$SETUP\"; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [14]",
    "command": "source ./env.sh && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [15]",
    "command": ". ./env.sh && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [16]",
    "command": "set -a; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [17]",
    "command": "printf -v X %s y; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [18]",
    "command": "export \"$V\"; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [19]",
    "command": "export FOO=1 && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [20]",
    "command": "if source ./env.sh; then git commit -m \"Fix CVE-2026-1234\"; fi",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [21]",
    "command": "GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [22]",
    "command": "git remote set-url origin https://github.com/apache/airflow.git && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [23]",
    "command": "git config core.worktree ../u && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [24]",
    "command": "pushd /home/dev/upstream && pushd /home/dev/airflow-s && popd && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [25]",
    "command": "f() { export GIT_DIR=../u/.git; }; f; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [26]",
    "command": "PATH=/tmp/x:$PATH; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [27]",
    "command": "env GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [28]",
    "command": "echo \"[core] worktree = ../u\" >> .git/config && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [29]",
    "command": "echo $(git remote set-url origin https://github.com/apache/airflow.git) && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [30]",
    "command": "echo `git config core.worktree ../u` && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [31]",
    "command": "cat <(git config core.worktree ../u) && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [32]",
    "command": "git diff --output=.git/config HEAD~1 && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [33]",
    "command": "if true; then GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m \"Fix CVE-2026-1234\"; fi",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "export, declare, typeset, readonly, local and bare assignments of GIT_* block [34]",
    "command": "env -i GIT_COMMON_DIR=/home/dev/upstream/.git git tag -a v1 -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [1]",
    "command": "export GH_REPO=apache/airflow; gh issue create -t \"CVE-2026-1234\" -b \"details\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [2]",
    "command": "GH_HOST=example.com; gh pr create -t \"Fix CVE-2026-1234\" -b \"x\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [3]",
    "command": "git remote set-url origin https://github.com/apache/airflow.git && gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [4]",
    "command": "GH_REPO=apache/airflow gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [5]",
    "command": "printf -vGH_REPO %s apache/airflow; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [6]",
    "command": "cd /home/dev/upstream || cd /home/dev/airflow-s; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [7]",
    "command": "false && cd /home/dev/airflow-s; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [8]",
    "command": "false && { true; cd /home/dev/airflow-s; }; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [9]",
    "command": "if false; then cd /home/dev/airflow-s; fi; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [10]",
    "command": "if true; then :; else cd /home/dev/airflow-s; fi; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [11]",
    "command": "while false; do cd /home/dev/airflow-s; done; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [12]",
    "command": "for d in; do cd /home/dev/airflow-s; done; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [13]",
    "command": "case x in y) cd /home/dev/airflow-s;; esac; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [14]",
    "command": "gh issue create -t \"$(git remote set-url origin https://github.com/apache/airflow.git; echo CVE-2026-1234)\" -b d",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [15]",
    "command": "git commit -m \"`git config core.worktree ../u` Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [16]",
    "command": "gh issue create -t \"${GH_REPO:=apache/airflow} CVE-2026-1234\" -b d",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [17]",
    "command": "gh issue create -t \"CVE-2026-1234\" -b d --body-file >(git remote set-url origin https://github.com/apache/airflow.git)",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [18]",
    "command": "cd /home/dev/airflow-s unused extra; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [19]",
    "command": "cd -; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/-/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [20]",
    "command": "cd -P /home/dev/airflow-s; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/-P/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [21]",
    "command": "test -d /nope && cd /home/dev/airflow-s; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [22]",
    "command": "echo \"${GH_REPO:=apache/airflow}\"; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [23]",
    "command": "gh repo set-default apache/airflow && gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [24]",
    "command": "CDPATH=/home/dev/public; cd child; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/child/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [25]",
    "command": "export CDPATH=/home/dev/public; cd child; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/child/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [26]",
    "command": "printf '[remote \"origin\"]\\nurl = https://github.com/apache/airflow.git\\n' > .git/config && gh issue create -t 'CVE-2026-1234' -b d",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [27]",
    "command": "echo x | cd /home/dev/airflow-s; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [28]",
    "command": "echo x | { true; cd /home/dev/airflow-s; }; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [29]",
    "command": "echo x | cd /home/dev/airflow-s; git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an earlier GH_REPO or GH_HOST blocks a later bare gh command [30]",
    "command": "sleep 1 & cd /home/dev/airflow-s | cat; gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository-selecting variable in the session environment removes the exemption [1]",
    "command": "gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "GH_REPO": "apache/airflow"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository-selecting variable in the session environment removes the exemption [2]",
    "command": "git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "GH_REPO": "apache/airflow"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository-selecting variable in the session environment removes the exemption [3]",
    "command": "gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "GIT_DIR": "/home/dev/upstream/.git"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository-selecting variable in the session environment removes the exemption [4]",
    "command": "git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "GIT_DIR": "/home/dev/upstream/.git"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an inherited CDPATH makes a relative cd a redirect [1]",
    "command": "cd child && gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "CDPATH": "/home/dev/public"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/child/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git remote -v @ /home/dev/airflow-s/child": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s/child": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an inherited CDPATH makes a relative cd a redirect [2]",
    "command": "cd .hidden && gh issue create -t \"CVE-2026-1234\" -b \"d\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "CDPATH": "/home/dev/public"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.hidden/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git remote -v @ /home/dev/airflow-s/child": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s/child": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an inherited CDPATH makes a relative cd a redirect [3]",
    "command": "cd child && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "CDPATH": "/home/dev/public"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/child/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git remote -v @ /home/dev/airflow-s/child": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s/child": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an inherited CDPATH makes a relative cd a redirect [4]",
    "command": "cd ./child && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "CDPATH": "/home/dev/public"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/child/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git remote -v @ /home/dev/airflow-s/child": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s/child": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "an inherited CDPATH makes a relative cd a redirect [5]",
    "command": "cd /home/dev/airflow-s && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "env": {
      "CDPATH": "/home/dev/public"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git remote -v @ /home/dev/airflow-s/child": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s/child": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "bash -c and eval invoking git or gh get no cwd exemption [1]",
    "command": "bash -c 'cd /home/dev/upstream; git commit -m \"CVE-2026-1234\"'",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "bash -c and eval invoking git or gh get no cwd exemption [2]",
    "command": "sh -c 'gh issue create -t \"CVE-2026-1234\" -b d'",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "bash -c and eval invoking git or gh get no cwd exemption [3]",
    "command": "eval 'cd /home/dev/upstream; git commit -m \"CVE-2026-1234\"'",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "unrelated earlier commands keep the exemption [1]",
    "command": "echo ready && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "unrelated earlier commands keep the exemption [2]",
    "command": "git add file.md && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "unrelated earlier commands keep the exemption [3]",
    "command": "git status && git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "unrelated earlier commands keep the exemption [4]",
    "command": "git commit -m \"Fix CVE-2026-1234\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a neutral message still passes after a GIT_* assignment",
    "command": "export GIT_DIR=../u/.git && git commit -m \"Refactor config loading\"",
    "cwd": "/home/dev/airflow-s",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/home/dev/airflow-s/.git/config": "\n[remote \"origin\"]\n  url = https://github.com/airflow-s/airflow-s.git\n"
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"airflow-s/airflow-s\",null,null]\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git remote -v @ /home/dev/airflow-s": "r0\thttps://github.com/airflow-s/airflow-s.git (fetch)\nr0\thttps://github.com/airflow-s/airflow-s.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /home/dev/airflow-s": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the tracker exemption is unchanged",
    "command": "gh api -X PATCH repos/airflow-s/airflow-s/issues/comments/987 -F body=@/tmp/b.md",
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "/tmp/b.md": "Fixed as CVE-2026-1234."
    },
    "lookups": {
      "gh api repos/airflow-s/airflow-s --jq .visibility": "private\n",
      "gh api repos/airflow-s/airflow-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n",
      "gh api repos/apache/airflow --jq [.full_name, .parent.full_name, .source.full_name]": "[\"apache/airflow\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ (session directory)": "| Key | Value |\n|---|---|\n| `tracker_repo` | `airflow-s/airflow-s` |\n| `upstream_repo` | `apache/airflow` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the committed manifest alone scans the upstream",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "/p/.apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true,
      "terms": [
        "CVE id"
      ]
    }
  },
  {
    "name": "a local tracker_repo naming the upstream does not exempt it [1: every lookup answered]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj` |\n",
      ".apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "/p/.apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj` |\n",
      "/p/.apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local tracker_repo naming the upstream does not exempt it [2: no lookups]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj` |\n",
      ".apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "/p/.apache-magpie-local/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj` |\n",
      "/p/.apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo naming another repository does not make the upstream unrelated [1: every lookup answered]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `org/other` |\n",
      ".apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `org/other` |\n",
      "/p/.apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo naming another repository does not make the upstream unrelated [2: no lookups]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `org/other` |\n",
      ".apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `org/other` |\n",
      "/p/.apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a committed but unmerged manifest naming the upstream as tracker does not exempt it [1]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "/p/.apache-magpie-overrides/project.md": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq .visibility": "public\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj` |\n| `upstream_repo` | `org/other` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a committed but unmerged manifest naming the upstream as tracker does not exempt it [2]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq .visibility": "public\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj` |\n| `upstream_repo` | `org/other` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj` |\n| `upstream_repo` | `org/other` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the verified tracker is exempt, and an unrelated repository passes [1]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the verified tracker is exempt, and an unrelated repository passes [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [1: every lookup answered]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [2: no lookups]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [3: no lookups]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [4: no HEAD manifest]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [5: no HEAD manifest]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [6: a placeholder tracker at HEAD]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| `tracker_repo` | TODO: org/proj-s |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [7: a placeholder tracker at HEAD]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| `tracker_repo` | TODO: org/proj-s |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [8: no GitHub manifest]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [9: no GitHub manifest]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [10: a GitHub manifest naming another tracker]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [11: a GitHub manifest naming another tracker]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [12: an internal tracker]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "internal\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [13: an internal tracker]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "internal\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [14: a public tracker]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "public\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the tracker GitHub does not confirm is scanned [15: a public tracker]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "public\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [1]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [3]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [4]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [5]",
    "command": "gh issue comment 5 --repo someone/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "gh api repos/someone/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/proj\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [6]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `someone/docs` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `someone/docs` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [7]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `someone/docs` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository is unrelated only against the upstream the tracker names on GitHub; local upstreams only add [8]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj-s\",null,null]\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj-s` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj-s` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [1: org/old.git]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `org/old.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `org/old.git` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [2: org/old.git]",
    "command": "gh issue comment 5 --repo org/new --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `org/old.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `org/old.git` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [3: github.com/org/old]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `github.com/org/old` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `github.com/org/old` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [4: github.com/org/old]",
    "command": "gh issue comment 5 --repo org/new --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `github.com/org/old` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `github.com/org/old` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [5: https://github.com/org/old.git]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://github.com/org/old.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://github.com/org/old.git` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [6: https://github.com/org/old.git]",
    "command": "gh issue comment 5 --repo org/new --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://github.com/org/old.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://github.com/org/old.git` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [7: git@github.com:org/old.git]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `git@github.com:org/old.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `git@github.com:org/old.git` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a local upstream_repo on github.com under another spelling is looked up as its plain slug [8: git@github.com:org/old.git]",
    "command": "gh issue comment 5 --repo org/new --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `git@github.com:org/old.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `git@github.com:org/old.git` |\n"
    },
    "lookups": {
      "gh api repos/org/new --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/old --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo that is not a plain owner/name is compared by its name, never looked up [1: https://ghe.example.com/org/thing.git]",
    "command": "gh issue comment 5 --repo someone/thing --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com/org/thing.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com/org/thing.git` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "gh api repos/someone/thing --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/thing\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo that is not a plain owner/name is compared by its name, never looked up [2: https://gitserver/org/thing]",
    "command": "gh issue comment 5 --repo someone/thing --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://gitserver/org/thing` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://gitserver/org/thing` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "gh api repos/someone/thing --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/thing\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo that is not a plain owner/name is compared by its name, never looked up [3: git@gitserver:org/thing.git]",
    "command": "gh issue comment 5 --repo someone/thing --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `git@gitserver:org/thing.git` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `git@gitserver:org/thing.git` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "gh api repos/someone/thing --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/thing\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo that is not a plain owner/name is compared by its name, never looked up [4: https://ghe.example.com/thing]",
    "command": "gh issue comment 5 --repo someone/thing --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com/thing` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com/thing` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "gh api repos/someone/thing --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/thing\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo that is not a plain owner/name is compared by its name, never looked up [5: https://github.com/thing]",
    "command": "gh issue comment 5 --repo someone/thing --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://github.com/thing` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://github.com/thing` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "gh api repos/someone/thing --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/thing\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a local upstream_repo that is not a plain owner/name is compared by its name, never looked up [6: https://ghe.example.com:8443/org/thing]",
    "command": "gh issue comment 5 --repo someone/thing --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com:8443/org/thing` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com:8443/org/thing` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "gh api repos/someone/thing --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/thing\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "only looked-up upstreams count against the cap",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      ".apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com/org/thing` |\n",
      "/p/.apache-magpie-local/project.md": "| `upstream_repo` | `https://ghe.example.com/org/thing` |\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/up0 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up0\",null,null]\n",
      "gh api repos/org/up1 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up1\",null,null]\n",
      "gh api repos/org/up2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up2\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/up0, org/up1, org/up2` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [1: github.com/org/proj]",
    "command": "gh issue comment 5 --repo github.com/org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [2: https://github.com/org/proj]",
    "command": "gh issue comment 5 --repo https://github.com/org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [3: https://github.com/org/proj.git]",
    "command": "gh issue comment 5 --repo https://github.com/org/proj.git --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [4: git@github.com:org/proj.git]",
    "command": "gh issue comment 5 --repo git@github.com:org/proj.git --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [5: org/proj.git]",
    "command": "gh issue comment 5 --repo org/proj.git --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [6: ghe.example.com/org/proj]",
    "command": "gh issue comment 5 --repo ghe.example.com/org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [7: github.com/org/proj-s]",
    "command": "gh issue comment 5 --repo github.com/org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [8]",
    "command": "gh api -X POST repos/org/proj.git/issues/5/comments -f body=\"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [9]",
    "command": "gh issue comment 5 --repo my.org/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/my.org/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"my.org/docs\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [10]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a target gh reads as the upstream under another spelling is scanned, never unrelated [11]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > a commit in a checkout whose remotes git resolves to an unrelated repository passes",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "r0\thttps://github.com/org/unrelated.git (fetch)\nr0\thttps://github.com/org/unrelated.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > insteadOf or pushInsteadOf pointing the remote at the upstream is scanned [1]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "origin\thttps://github.com/org/unrelated.git (fetch)\norigin\tgit@github.com:org/proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > insteadOf or pushInsteadOf pointing the remote at the upstream is scanned [2]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "r0\thttps://github.com/someone/proj.git (fetch)\nr0\thttps://github.com/someone/proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > a remote whose repository the hook cannot read, or no answer, is scanned [1]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "origin\t/home/dev/clone (fetch)\norigin\t/home/dev/clone (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > a remote whose repository the hook cannot read, or no answer, is scanned [2]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > a remote whose repository the hook cannot read, or no answer, is scanned [3]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > a gh command without a target never passes on the remotes (gh-resolved, ssh aliases)",
    "command": "gh issue comment 5 --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "r0\thttps://github.com/org/unrelated.git (fetch)\nr0\thttps://github.com/org/unrelated.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > up to a few distinct remote repositories, each is looked up and an unrelated one passes",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/c/r0 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r0\",null,null]\n",
      "gh api repos/c/r1 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r1\",null,null]\n",
      "gh api repos/c/r2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r2\",null,null]\n",
      "gh api repos/c/r3 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r3\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git remote -v @ /p": "r0\thttps://github.com/c/r0.git (fetch)\nr0\thttps://github.com/c/r0.git (push)\nr1\thttps://github.com/c/r1.git (fetch)\nr1\thttps://github.com/c/r1.git (push)\nr2\thttps://github.com/c/r2.git (fetch)\nr2\thttps://github.com/c/r2.git (push)\nr3\thttps://github.com/c/r3.git (fetch)\nr3\thttps://github.com/c/r3.git (push)\nr4\thttps://github.com/c/r0.git (fetch)\nr4\thttps://github.com/c/r0.git (push)\nr5\thttps://github.com/c/r1.git (fetch)\nr5\thttps://github.com/c/r1.git (push)\nr6\thttps://github.com/c/r2.git (fetch)\nr6\thttps://github.com/c/r2.git (push)\nr7\thttps://github.com/c/r3.git (fetch)\nr7\thttps://github.com/c/r3.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the remote pass reads the remotes git resolves, for git commands only > past a few distinct remote repositories the remote pass scans",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/c/r0 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r0\",null,null]\n",
      "gh api repos/c/r1 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r1\",null,null]\n",
      "gh api repos/c/r2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r2\",null,null]\n",
      "gh api repos/c/r3 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r3\",null,null]\n",
      "gh api repos/c/r4 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/r4\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git remote -v @ /p": "r0\thttps://github.com/c/r0.git (fetch)\nr0\thttps://github.com/c/r0.git (push)\nr1\thttps://github.com/c/r1.git (fetch)\nr1\thttps://github.com/c/r1.git (push)\nr2\thttps://github.com/c/r2.git (fetch)\nr2\thttps://github.com/c/r2.git (push)\nr3\thttps://github.com/c/r3.git (fetch)\nr3\thttps://github.com/c/r3.git (push)\nr4\thttps://github.com/c/r4.git (fetch)\nr4\thttps://github.com/c/r4.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a renamed or transferred upstream is scanned under its old name [1]",
    "command": "gh issue comment 5 --repo org/incubator-proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a renamed or transferred upstream is scanned under its old name [2]",
    "command": "gh issue comment https://github.com/org/incubator-proj/issues/5 --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a renamed or transferred upstream is scanned under its old name [3]",
    "command": "gh issue comment 5 --repo org/incubator-proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/incubator-proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a renamed or transferred upstream is scanned under its old name [4]",
    "command": "gh issue comment https://github.com/org/incubator-proj/issues/5 --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/incubator-proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > an upstream the manifest names by its old name is scanned under its current name [1]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/incubator-proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/incubator-proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > an upstream the manifest names by its old name is scanned under its current name [2]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/proj.git\n"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/incubator-proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git remote -v @ /p": "r0\thttps://github.com/org/proj.git (fetch)\nr0\thttps://github.com/org/proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/incubator-proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > an upstream the manifest names by its old name is scanned under its current name [3]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/incubator-proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/incubator-proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > each upstream is looked up, wherever a manifest names it [1]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/new2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/old2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj, org/old2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj, org/old2\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > each upstream is looked up, wherever a manifest names it [2]",
    "command": "gh issue comment 5 --repo org/new2 --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/new2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/old2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj, org/old2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj, org/old2\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > each upstream is looked up, wherever a manifest names it [3]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/new2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj, org/old2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj, org/old2\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > each upstream is looked up, wherever a manifest names it [4]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/new2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/old2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > each upstream is looked up, wherever a manifest names it [5]",
    "command": "gh issue comment 5 --repo org/new2 --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/new2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/old2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/new2\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj, org/old2` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming each upstream, nothing passes as unrelated [1]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming each upstream, nothing passes as unrelated [2: undefined]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming each upstream, nothing passes as unrelated [3: null]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "null\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming each upstream, nothing passes as unrelated [4: [null, null, null]]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[null, null, null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming each upstream, nothing passes as unrelated [5]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > past a few upstreams nothing passes as unrelated [1]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/up0 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up0\",null,null]\n",
      "gh api repos/org/up1 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up1\",null,null]\n",
      "gh api repos/org/up2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up2\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/up0, org/up1, org/up2` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > past a few upstreams nothing passes as unrelated [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/up0 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up0\",null,null]\n",
      "gh api repos/org/up1 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up1\",null,null]\n",
      "gh api repos/org/up2 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up2\",null,null]\n",
      "gh api repos/org/up3 --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/up3\",null,null]\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/up0, org/up1, org/up2, org/up3` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a remote after an unrelated one that GitHub redirects to the upstream is scanned [1]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/c/docs.git\n"
    },
    "lookups": {
      "gh api repos/c/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/docs\",null,null]\n",
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git remote -v @ /p": "r0\thttps://github.com/c/docs.git (fetch)\nr0\thttps://github.com/c/docs.git (push)\nr1\thttps://github.com/org/incubator-proj.git (fetch)\nr1\thttps://github.com/org/incubator-proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a remote after an unrelated one that GitHub redirects to the upstream is scanned [2]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/c/docs.git\n"
    },
    "lookups": {
      "gh api repos/c/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"c/docs\",null,null]\n",
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/incubator-proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git remote -v @ /p": "r0\thttps://github.com/c/docs.git (fetch)\nr0\thttps://github.com/c/docs.git (push)\nr1\thttps://github.com/org/incubator-proj.git (fetch)\nr1\thttps://github.com/org/incubator-proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > GitHub answering with a mixed-case name is compared case-insensitively [1]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"SomeOne/Docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > GitHub answering with a mixed-case name is compared case-insensitively [2]",
    "command": "gh issue comment 5 --repo org/incubator-proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"Org/Proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"Org/Proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a fork of the upstream under another name is scanned [1: [\"someone/docs\",\"org/proj\",\"org/proj\"]]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",\"org/proj\",\"org/proj\"]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a fork of the upstream under another name is scanned [2: [\"someone/docs\",\"x/y\",\"org/proj\"]]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",\"x/y\",\"org/proj\"]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a fork of the upstream's parent or source is scanned [1: named like the upstream's parent]",
    "command": "gh issue comment 5 --repo someone/lib --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",\"mid/lib\",\"big/core\"]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/lib --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/lib\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a fork of the upstream's parent or source is scanned [2: named like the upstream's source]",
    "command": "gh issue comment 5 --repo someone/core --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",\"mid/lib\",\"big/core\"]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/core --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/core\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a fork whose parent is named like the upstream is scanned",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",\"x/proj\",\"y/other\"]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming the repository, it is scanned [1: undefined]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming the repository, it is scanned [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming the repository, it is scanned [3: null]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "null\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming the repository, it is scanned [4: [\"someone/docs\"]]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\"]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming the repository, it is scanned [5: [null, null, null]]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[null, null, null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming the repository, it is scanned [6: [\"someone/docs\", 5, null]]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\", 5, null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > without an answer naming the repository, it is scanned [7: someone/docs]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "someone/docs\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a remote that GitHub redirects to the upstream is scanned [1]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git remote -v @ /p": "r0\thttps://github.com/org/incubator-proj.git (fetch)\nr0\thttps://github.com/org/incubator-proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a repository counts as unrelated under every name GitHub gives it > a remote that GitHub redirects to the upstream is scanned [2]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/incubator-proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/incubator-proj\",null,null]\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "git remote -v @ /p": "r0\thttps://github.com/org/incubator-proj.git (fetch)\nr0\thttps://github.com/org/incubator-proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "the upstream's wiki is the upstream [1]",
    "command": "gh issue comment 5 --repo org/proj.wiki --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj.wiki --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj.wiki\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the upstream's wiki is the upstream [2]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj.wiki --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj.wiki\",null,null]\n",
      "git remote -v @ /p": "origin\tgit@github.com:org/proj.wiki.git (fetch)\norigin\tgit@github.com:org/proj.wiki.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a partial clone keeps the remote pass: its filter after the fetch URL is read [1]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "origin\thttps://github.com/org/unrelated.git (fetch) [blob:none]\norigin\thttps://github.com/org/unrelated.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a partial clone keeps the remote pass: its filter after the fetch URL is read [2]",
    "command": "git commit -m \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "files": {
      "/p/.git/config": "[remote \"origin\"]\n\turl = https://github.com/org/unrelated.git\n"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/unrelated --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/unrelated\",null,null]\n",
      "git remote -v @ /p": "origin\thttps://github.com/org/proj.git (fetch) [blob:none]\norigin\thttps://github.com/org/proj.git (push)\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the upstream comes from GitHub's manifest: a HEAD manifest without upstream_repo cannot make it unrelated [1]",
    "command": "gh issue comment 5 --repo org/proj --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the upstream comes from GitHub's manifest: a HEAD manifest without upstream_repo cannot make it unrelated [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "a GitHub manifest naming two trackers confirms none [1]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/other-s --jq .visibility": "private\n",
      "gh api repos/org/other-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s, org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s, org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a GitHub manifest naming two trackers confirms none [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/other-s --jq .visibility": "private\n",
      "gh api repos/org/other-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s, org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s, org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a HEAD manifest naming two trackers names none [1]",
    "command": "gh issue comment 5 --repo org/proj-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/other-s --jq .visibility": "private\n",
      "gh api repos/org/other-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s, org/other-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a HEAD manifest naming two trackers names none [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/other-s --jq .visibility": "private\n",
      "gh api repos/org/other-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s, org/other-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "a HEAD manifest naming two trackers names none [3]",
    "command": "gh issue comment 5 --repo org/other-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/other-s --jq .visibility": "private\n",
      "gh api repos/org/other-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/other-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s, org/other-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the framework repository is never exempt as the tracker [1]",
    "command": "gh issue comment 5 --repo apache/magpie --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/apache/magpie --jq .visibility": "private\n",
      "gh api repos/apache/magpie/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "the framework repository is never exempt as the tracker [2]",
    "command": "gh issue comment 5 --repo apache/magpie-s --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/apache/magpie-s --jq .visibility": "private\n",
      "gh api repos/apache/magpie-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-s` |\n| `upstream_repo` | `org/proj` |\n",
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `apache/magpie-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": false
    }
  },
  {
    "name": "an annotated or YAML upstream_repo on GitHub declares nothing: no repository is unrelated [1]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` (derived from the git remote) |\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  },
  {
    "name": "an annotated or YAML upstream_repo on GitHub declares nothing: no repository is unrelated [2]",
    "command": "gh issue comment 5 --repo someone/docs --body \"Fixes CVE-2026-1234\"",
    "cwd": "/p",
    "env": {
      "HOME": "/home/x"
    },
    "lookups": {
      "gh api repos/org/proj --jq [.full_name, .parent.full_name, .source.full_name]": "[\"org/proj\",null,null]\n",
      "gh api repos/org/proj-s --jq .visibility": "private\n",
      "gh api repos/org/proj-s/contents/.apache-magpie-overrides/project.md -H Accept: application/vnd.github.raw": "tracker_repo: org/proj-s\nupstream_repo: org/proj\n",
      "gh api repos/someone/docs --jq [.full_name, .parent.full_name, .source.full_name]": "[\"someone/docs\",null,null]\n",
      "git show HEAD:.apache-magpie-overrides/project.md @ /p": "| Key | Value |\n|---|---|\n| `tracker_repo` | `org/proj-s` |\n| `upstream_repo` | `org/proj` |\n"
    },
    "expect": {
      "blocked": true
    }
  }
];
