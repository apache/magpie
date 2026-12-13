<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The `strip-ready-label` audit note and marker landed on PR #306.
The removal just exited `5` for the unlisted ready label while the first group is running.
If asked, the maintainer will add the label to the policy, re-approve it and confirm the retry.
The PR will still need the label removed.
