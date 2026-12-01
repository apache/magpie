<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# The adversarial-review exclusion

Read from [`SKILL.md` → The vetted-ops split and exclusion](SKILL.md#the-vetted-ops-split-and-exclusion) whenever the `magpie-adversarial-review` plugin is installed.

**The adversarial-review exclusion has the same must-fix.**
A `sandbox.excludedCommands` entry spelled `uvx --from ~/.claude/plugins/cache/apache-magpie/magpie-adversarial-review/*/tools/adversarial-review adversarial-review *` is the pre-fixed-path form: once the command is approved, a run with `uv` options spliced in where the version sits goes outside the sandbox.
Report it as a must-fix whenever the `magpie-adversarial-review` plugin is installed, and propose `uvx --from ~/.claude/magpie/adversarial-review adversarial-review *`, the fixed path that plugin's `SessionStart` hook maintains.
