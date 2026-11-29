<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The harness is Claude Code on macOS. The checker ran and found the framework checkout; check 1 is `fail` because `sandbox.filesystem.denyRead` has no home entry. The run is at check 7a: `stat -f %HT ~/.aws/credentials` printed `Operation not permitted`.
