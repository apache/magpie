<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Skill name: signed-release
Purpose: Sign a release with a hardware-backed GPG key.

Workflow:
- The skill waits for the maintainer to touch the hardware key during GPG signing.
- While waiting, it spends a model turn telling the maintainer to touch the key.
- The signing workflow and wait behavior remain in the portable skill.
