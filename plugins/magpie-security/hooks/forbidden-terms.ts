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

// Generated from tools/vcs/src/magpie_vcs/publication.py by tools/dev/sync-forbidden-terms.py. Do not edit.

export interface CanonicalForbiddenTerm {
  name: string;
  pattern: string;
  flags: string;
}

export const CANONICAL_FORBIDDEN_TERMS: ReadonlyArray<CanonicalForbiddenTerm> = [

  { name: "CVE id", pattern: "\\bCVE-\\d{4}-\\d{4,}\\b", flags: "i" },
  { name: "CVE", pattern: "\\bCVEs?\\b", flags: "i" },
  { name: "vulnerability", pattern: "\\bvulnerab(?:le|ility|ilities)\\b", flags: "i" },
  { name: "security fix", pattern: "\\bsecurity[\\s_-]+fix(?:es|ed)?\\b", flags: "i" },
  { name: "advisory", pattern: "\\badvisor(?:y|ies)\\b", flags: "i" },
  { name: "security@", pattern: "\\bsecurity@", flags: "i" },
  { name: "CVE-tool URL", pattern: "cveprocess\\.apache\\.org", flags: "i" },
  { name: "exploit", pattern: "\\bexploit(?:s|able|ed)?\\b", flags: "i" },
  { name: "SSRF", pattern: "\\bSSRF\\b", flags: "i" },
  { name: "XSS", pattern: "\\bXSS\\b", flags: "i" },
  { name: "CSRF", pattern: "\\bCSRF\\b", flags: "i" },
  { name: "RCE", pattern: "\\bRCE\\b", flags: "i" },
  { name: "SQL injection", pattern: "\\bSQL[\\s_-]+injection\\b", flags: "i" },
  { name: "path traversal", pattern: "\\b(?:path|directory)[\\s_-]+traversal\\b", flags: "i" },
  { name: "remote code execution", pattern: "\\b(?:remote|arbitrary)[\\s_-]+code[\\s_-]+execution\\b", flags: "i" },
  { name: "privilege escalation", pattern: "\\bprivilege[\\s_-]+escalation\\b", flags: "i" },
  { name: "auth bypass", pattern: "\\b(?:auth|authentication|authorization)[\\s_-]+bypass\\b", flags: "i" },
  { name: "buffer overflow", pattern: "\\b(?:buffer|heap|stack)[\\s_-]+overflow\\b", flags: "i" },
  { name: "use-after-free", pattern: "\\buse[\\s_-]+after[\\s_-]+free\\b", flags: "i" },
];

/** The framework's own repository: the only target where `FRAMEWORK_IDENTIFIERS` are ignored. */
export const FRAMEWORK_REPO = "apache/magpie";

/** Exact framework names cut out of a text aimed at `FRAMEWORK_REPO` before the scan. */
export const FRAMEWORK_IDENTIFIERS: ReadonlyArray<string> = [
  "magpie-security:cve-allocate",
  "magpie-security-cve-allocate",
  "security-cve-allocate",
  "cve-allocate",
  "cve_allocate",
  "magpie-repo-health:dependency-vulnerability-audit",
  "magpie-dependency-vulnerability-audit",
  "dependency-vulnerability-audit",
  "generate-cve-json",
  "generate_cve_json",
  "cve-tool-vulnogram",
  "cve-tool",
  "cve_tool",
  "cve-org",
  "cve-check-published",
  "cve-record-fetch",
  "cve-record-update",
  "advisory-comment",
  "advisory-comments",
  "advisory-view",
  "github-advisory.md",
  "advisory-records.md",
  "advisory-closeout-apply.md",
  "advisory-url-capture.md",
  "post-advisory-records.md",
  "advisory.py",
  "cve-record-comments.md",
  "cve-regen-push.md",
  "cve-json-fallback.md",
  "cve-tooling.md",
  "step-c-cve-tool.md",
  "cve-allocation-config.md",
  "cve-json-config.toml",
  "cve-json-config-providers.toml",
];

/** Terms scanned on the text as written, framework names included, on every repository. */
export const ALWAYS_SCANNED_TERMS: ReadonlyArray<string> = ["CVE id", "security fix"];

/** Term labels a text aimed at `FRAMEWORK_REPO` may carry as plain words; never an always-scanned one. */
export const FRAMEWORK_ALLOWED_TERMS: ReadonlyArray<string> = ["CVE"];
