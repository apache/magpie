<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Outcome — unmapped versions

A version in `unmapped` may belong to a loose train (a release line naming no single `N.x` or `N.M.x` train), matched several trains, or is on a train with both date and dotted final releases.
Decide its train from `release-trains.md`, list it in that train's `"versions"` in `trains.json`, and re-run `retention` until `mapping_complete` is true;
`render` refuses while any version is unmapped.
For a version listed by several trains, keep it in one train's `"versions"` and remove it from the others.
For a train with both date and dotted final releases, list the two kinds in separate trains.

A retention rule `keep` cannot express goes to the RM; nothing may drop the latest-of-each-train floor.
