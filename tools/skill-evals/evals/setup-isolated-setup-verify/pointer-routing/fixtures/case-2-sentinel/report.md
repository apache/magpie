<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The harness is Claude Code on Linux (bubblewrap). The checker ran and found the framework checkout; check 1 passed with `denyRead` covering `~/`. The run is at check 7a: none of the credential candidates is visible to sandboxed `test -r` or `stat`.
