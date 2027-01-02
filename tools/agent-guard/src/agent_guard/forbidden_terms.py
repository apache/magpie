# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
"""Terms never published before disclosure (DEFAULT_TERMS, which every consumer
compiles with re.IGNORECASE | re.ASCII), and the framework names a text aimed at
the framework repository may carry.

Generated from tools/vcs/src/magpie_vcs/publication.py by
tools/dev/sync-forbidden-terms.py. Do not edit.
"""

DEFAULT_TERMS: tuple[tuple[str, str], ...] = (
    ("CVE id", r"\bCVE-\d{4}-\d{4,}\b"),
    ("CVE", r"\bCVEs?\b"),
    ("vulnerability", r"\bvulnerab(?:le|ility|ilities)\b"),
    ("security fix", r"\bsecurity[\s_-]+fix(?:es|ed)?\b"),
    ("advisory", r"\badvisor(?:y|ies)\b"),
    ("security@", r"\bsecurity@"),
    ("CVE-tool URL", r"cveprocess\.apache\.org"),
    ("exploit", r"\bexploit(?:s|able|ed)?\b"),
    ("SSRF", r"\bSSRF\b"),
    ("XSS", r"\bXSS\b"),
    ("CSRF", r"\bCSRF\b"),
    ("RCE", r"\bRCE\b"),
    ("SQL injection", r"\bSQL[\s_-]+injection\b"),
    ("path traversal", r"\b(?:path|directory)[\s_-]+traversal\b"),
    ("remote code execution", r"\b(?:remote|arbitrary)[\s_-]+code[\s_-]+execution\b"),
    ("privilege escalation", r"\bprivilege[\s_-]+escalation\b"),
    ("auth bypass", r"\b(?:auth|authentication|authorization)[\s_-]+bypass\b"),
    ("buffer overflow", r"\b(?:buffer|heap|stack)[\s_-]+overflow\b"),
    ("use-after-free", r"\buse[\s_-]+after[\s_-]+free\b"),
)

#: The framework's own repository: the only target where the names below are ignored.
FRAMEWORK_REPO = "apache/magpie"

#: Exact framework names cut out of a text aimed at FRAMEWORK_REPO before the scan.
FRAMEWORK_IDENTIFIERS: tuple[str, ...] = (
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
)

#: Terms scanned on the text as written, framework names included, on every repository.
ALWAYS_SCANNED_TERMS: tuple[str, ...] = ("CVE id", "security fix")

#: Term labels a text aimed at FRAMEWORK_REPO may carry as plain words; never an always-scanned one.
FRAMEWORK_ALLOWED_TERMS: tuple[str, ...] = ("CVE",)
