<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# H-BR-03 · Protect branch history

The default branch and each release branch must resist both force pushes and deletion.

## Why it matters

**What it is.** A rule that blocks force pushes to, and deletion of, the default branch and every release branch.

**What it protects.** The history your releases were built from, and the reviews recorded in it.

**If you skip it.** Anyone with write access, or a stolen token, can force-push a rewritten history that drops a fix or carries a commit no pull request ever showed.
Deleting a release branch also removes the patch line until someone restores it from a clone.

**Before you turn it on.** Nobody can force-push to these branches any more, so a bad merge is undone with a revert commit rather than by rewriting history.
Scripts that delete or rewrite release branches fail.
Cover release branches by a name pattern, not by the current branch's name, so the next release branch is protected as well; a repository admin sets the rule.

## How it is checked

- **GitHub API** Match the full branch names against the include and exclude patterns of active rulesets.
  Look for both `non_fast_forward` and `deletion` and inspect bypasses for each.

**Pitfall** A rule covering the current release by name can leave the next release branch unprotected.

## Change routes

- `self-admin` Propose both restrictions in an API ruleset covering the default and release patterns.
- `delegated` Draft an admin request with the missing restriction and affected branch patterns.
- `asf` Add both rules under `github.rulesets` in an `.asf.yaml` PR.
