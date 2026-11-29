<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

## launcher-outdated — `magpie-python` is older than this Magpie

`facts.path` is the `magpie-python` launcher every Magpie tool, skill step and hook starts Python through.
It reports version `<facts.installed>`; this Magpie ships version `<facts.expected>`.
It still runs, but without what the newer one changed.

1. **Tell the user in one line:**

   > Magpie's `magpie-python` launcher is out of date (`<facts.installed>`, this Magpie ships `<facts.expected>`).

2. **Propose `/magpie-setup:upgrade`**, which prints the install command for the user's own terminal.

Never write the launcher from here: `~/.local/bin` is outside what the sandbox may write, which is the point.
Then carry on with the user's request.
