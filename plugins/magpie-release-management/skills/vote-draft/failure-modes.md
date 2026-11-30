<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# release-vote-draft — failure modes

| Symptom | Likely cause | Remediation |
|---|---|---|
| Pre-flight blocked — verify-rc not run | `release-verify-rc` was skipped, or reported on another RC | Run it, or pass `--skip-verify-check <reason>` |
| Pre-flight blocked — expedited window | `vote_window_hours` < 72 and no `--expedited` | Pass `--expedited <reason>` or raise `vote_window_hours` |
| Render refused — metadata missing | Planning issue lacks the staging URL, tag URL, changelog URL, SVN revision or ATR page | Provide the missing value in the planning issue body |
| Render refused — Nexus staging repository | the staging id from `--nexus-staging-repo` or `release-build.md` is neither a `<name>-NNNN` id (such as `maven-2471` or `orgapachecommons-1965`) nor a URL carrying one | Read the id from the planning issue for this RC, or from `release-build.md § JVM artefact checks` when the issue does not carry it; never invent it |
| Subject template renders incorrectly | `vote_subject_template` has unsubstituted placeholders | Check `<project-config>/release-management-config.md` |
| `vote_verification_doc_url` unset | Config predates the *How to verify* section | Add the key (`release-management-config.md § Vote`); until then the body links the framework's `docs/release-management/reproducibility.md` and says the project page is missing |
| Reproducibility record missing from the planning issue | `release-rc-cut` ran before the record was added, or the RM did not paste `repro-archive build`'s output back | Add the commit / `SOURCE_DATE_EPOCH` / sha512 to the planning issue; the body omits the lines rather than guessing |
