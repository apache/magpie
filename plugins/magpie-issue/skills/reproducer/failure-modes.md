<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Failure modes

| Symptom | Likely cause | Remediation |
|---|---|---|
| Tracker fetch returns 404 | Issue key typo or tracker access broken | Surface the key; stop |
| Runtime not on PATH | Build prerequisite not run, or `runtime-invocation.md` recipe misconfigured | Stop, point at `<project-config>/runtime-invocation.md` |
| Reproducer's import fails because of API evolution | Class moved or removed since the issue was filed | Apply API-evolution adaptation per [`extraction.md` → *"API-evolution adaptation"*](extraction.md#api-evolution-adaptation); do not classify as `still-fails-different` |
| Run times out repeatedly at the default | Reporter notes long-running behaviour | Bump `--timeout`; record the bump in evidence |
| `passes` verdict but stderr contains resolution errors | Dependency-resolving runtime swallowed the error; body never ran | Re-classify as `cannot-run-dependency`; check the protocol in [`runtime-recipes.md` → *"Network and dependency handling"*](runtime-recipes.md#network-and-dependency-handling) |
| Verification regex matches a near-prefix (e.g. `xs` matching `xsi`) | Substring-match trap | Use anchored regex or parsed-tree inspection per [`verification.md` → *"Substring-match pitfalls"*](verification.md#substring-match-pitfalls) |
| Working tree dirty after the run | The adaptation wrote a file under the source tree and Step 11 didn't reset | Add the path to the reset list in [`runtime-recipes.md` → *"Working-tree hygiene"*](runtime-recipes.md#working-tree-hygiene) |
| Probe surfaces a new bug in a sibling type | Cross-family probe signal beyond the original report | Record in `verdict.json.cross_type_probe.findings`; flag new-issue candidate to the user per [`probe-templates.md` → *"New-bug-in-sibling-type"*](probe-templates.md#new-bug-in-sibling-type) |
| `setup-isolated-setup-verify` reports ✗ / ⚠ on sandbox or clean-env | Secure agent setup not installed or drifted | Stop; run [`setup-isolated-setup-install`](../../../magpie-setup/skills/isolated-setup-install/SKILL.md) or `setup-isolated-setup-update`; never run the reproducer outside isolation |
| Operator declines the Step 5.5 confirmation | Adapted code looks unsafe, or an unattended run with nobody to confirm the adapted code | Classify `cannot-run-environment`; note consent withheld; do not invoke `<runtime>` |
