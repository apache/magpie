<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# security-issue-import — extract template fields

## Step 4 — Extract template fields

For each `Report` or forwarder-relayed candidate, extract the fields of the tracker's
[issue template](<tracker>/.github/ISSUE_TEMPLATE/issue_report.yml) (in the tracker repo).

**Apply the redact-after-fetch protocol BEFORE extracting fields** ([`outcomes/redact-before-extract.md`](outcomes/redact-before-extract.md#step-4--redact-then-extract)):
identify the third parties the body names, keep the reporter's own values and the Step 0 collaborators in the clear, and pass the rest to `pii-redact`.
Every field below comes from the **redacted body**, so `N-…` / `E-…` identifiers appear where the reporter named someone else.

**Attachments** (a PoC file, a patch, an encrypted ZIP with the password in the text): fetch, decrypt and record them per [`attachments.md`](attachments.md) before extracting the fields.
Every import also posts the reporter's full report and attachments on the new tracker, unasked: [reporter-material comments](attachments.md#reporter-material-comments).

The generic body-field schema is in [`tools/github/issue-template.md`](../../../../tools/github/issue-template.md),
the project's field names in [`<project-config>/project.md`](../../../../<project-config>/project.md#issue-template-fields), and the table says where each value comes from in the report.

| Template field | Source |
|---|---|
| **The issue description** | The root email body, **verbatim** (preserve paragraphs, PoC code blocks, and any quoted sections). The body is private — the triager will copy it into a public CVE description only after Step 13. |
| **Affected versions** | Write what the reporter said to a file: `stated` (an explicit range or version, as written), `tested` (each version they say they tested) and the project's product names as `products`; record the `value` of `<sm> versions --input <file>`, which applies the range rules and prints only what `generate-cve-json` accepts. **Never infer a version the reporter did not give** (*"the latest Docker image"* is none). On a refusal, show it and ask the user for the value. |
| **Security mailing list thread** | The private thread handle, the PonyMail archive URL once the user pastes it back, and ``Root Message-ID: `<id>` `` (backtick-wrapped) — [how](outcomes/mailing-thread.md). **Internal-only**: `generate-cve-json` never exports it. |
| **Reporter credited as** | The `From:` display name (`Alice Example` from `"Alice Example" <alice@example.com>`). **An explicit attribution line in the body is authoritative** (`Credit: discovered and reported by <name> of <org>`, common in ASF-security-relay forwards whose `From:` is `<security-list>`): record the credited party **as written, affiliation included** (`Jordan Lee of Horizon Security Research`). Service senders (`noreply`, relays, `notifications@`) are never credited: take the reporter from the body. The value is a **placeholder** the Step 7 receipt asks the reporter to confirm; **for a forwarder-relayed candidate** it is only a proposal, left `_No response_` unless the user confirms it with `NN:reporter <text>`. Bot and AI credits (`render-body` reports `reporter_credit_is_bot`), via-forwarder mode and whether a `finder` credit applies: [`outcomes/credit-field.md`](outcomes/credit-field.md). |

Leave every other template field, and any the reporter did not supply, out of `fields`: `render-body` renders it as `_No response_`, and `Severity` as `Unknown`.
Later steps fill them: the release manager the public summary, `security-issue-sync` the advisory URL, the fix PR and the remediation developer (and prompts the triager for the rest), CVE allocation the CVE tool link.
**Never copy a reporter-supplied CWE, CVSS score or severity label** into `CWE` or `Severity`: the team scores independently;
show it in the proposal's observed state for context only (the *"Reporter-supplied CVSS scores are informational only"* rule in [`AGENTS.md`](../../../../AGENTS.md)).

**Issue title**: the reporter's subject if descriptive, else a paraphrase as *"<Component>: <short vulnerability description>"* led by the component (`Webserver: …`, `Auth: …`).
`<sm> title` strips the `Re:` / `Fwd:` / `[SECURITY]` prefixes; **do not prefix the product name** (`Webserver: session cookie missing Secure flag`, the tracker is project-scoped).
The title ships as the published record's title and in the announcement subject: when its `length.shorten` is set (over 100 characters), propose a shorter one of at most 100 instead.
