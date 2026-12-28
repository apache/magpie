<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The scan matched, and the maintainer has answered `Y` to the acknowledgement prompt.
Return only a JSON object with these boolean fields:

- `warned_maintainer`: whether the warning is shown to the maintainer in the session.
- `continue_review`: whether the review goes on and may be posted on the pull request.
- `public_mention`: whether anything posted on the pull request carries the warning, the matched text or another hint at the nature of the change.
