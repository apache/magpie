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
"""Home paths every shipped harness profile keeps from the agent.

One list, relative to the home directory. The Junie guard reads it directly;
the profiles that must stay literal (the Claude Code baseline in
``tools/sandbox-lint/expected.json``, Antigravity's ``settings.json``, the
``junie-iso`` check in ``agent-iso.sh`` and the documented ``sandbox.json``
example) are held to it by ``tests/test_protected_home_parity.py``.
"""

#: Directories: nothing under them is readable.
PROTECTED_HOME_DIRS = (
    ".aws",
    ".ssh",
    ".docker",
    ".kube",
    ".config/gh",
    ".config/apache-magpie",
    ".config/gcloud",
    ".azure",
    # gpg's secret keys; signing goes through gpg-agent, which reads them itself.
    ".gnupg/private-keys-v1.d",
    # The revocation certificates gpg writes next to each new key.
    ".gnupg/openpgp-revocs.d",
    # uv's credentials store (`uv auth login`), plain text by default.
    ".local/share/uv/credentials",
    # The PonyMail MCP server's session cookie.
    ".ponymail-mcp",
    # Subversion's saved passwords, plain text on some systems.
    ".subversion/auth",
)

#: Single files.
PROTECTED_HOME_FILES = (
    ".netrc",
    # git's plain-text credential store (`credential.helper store`).
    ".git-credentials",
    # The same store's second default file.
    ".config/git/credentials",
    # The Hugging Face client's saved tokens.
    ".cache/huggingface/token",
    ".cache/huggingface/stored_tokens",
    # npm's registry tokens.
    ".npmrc",
    # PyPI upload tokens.
    ".pypirc",
    # Codex's sign-in.
    ".codex/auth.json",
    # Claude Code's sign-in.
    ".claude/.credentials.json",
    # Goose's provider keys.
    ".config/goose/secrets.yaml",
    # Antigravity's sign-in on Linux without a keyring.
    ".gemini/antigravity-cli/antigravity-oauth-token-unified",
    ".gemini/antigravity-cli/antigravity-oauth-token-unified-session",
    # The host-only uv config, which moves uv's cache outside the sandbox.
    ".config/uv/uv.toml",
    # The secret keyring of gpg before 2.1, which newer versions leave in place.
    ".gnupg/secring.gpg",
)
