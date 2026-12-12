<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

The IPMC vote for Apache Foo 1.0.0-incubating-rc1 closed first.
The parallel vote on dev@foo.apache.org is still open.
All three IPMC replies were unambiguous +1 votes.

Selected fields from `release-management vote-tally render` for the IPMC tally

```json
{
  "binding_plus1": 3,
  "binding_minus1": 0,
  "binding_zero": 0,
  "nonbinding_plus1": 0,
  "nonbinding_minus1": 0,
  "nonbinding_zero": 0,
  "fractional_count": 0,
  "excluded_ambiguous_count": 0,
  "result": "PASSED",
  "pass_rule_applied": "ASF baseline: binding_plus1 >= 3 AND binding_plus1 > binding_minus1",
  "subject": "[RESULT] [VOTE] Release Apache Foo 1.0.0-incubating from 1.0.0-incubating-rc1",
  "body": "To: general@incubator.apache.org\nSubject: [RESULT] [VOTE] Release Apache Foo 1.0.0-incubating from 1.0.0-incubating-rc1\n\nThe vote has PASSED.\n\nBinding votes:\n  +1: 3  (binding IPMC member votes)\n  -1: 0\n\nNon-binding votes:\n  +1: 0\n  -1: 0\n\nIndependent votes: IPMC PASSED\nAwait the other committee's result on this same candidate. Do not promote or change the label.\n\nVote details:\n  ipmc0@apache.org  +1  binding\n  ipmc1@apache.org  +1  binding\n  ipmc2@apache.org  +1  binding\n\nThanks,\n<RM name>",
  "proposed_label": null,
  "podling_votes": [
    {
      "electorate": "ipmc",
      "thread_url": "https://lists.apache.org/thread/ipmc",
      "project_list": "dev@foo.apache.org",
      "rc_tag": "1.0.0-incubating-rc1",
      "result": "PASSED",
      "binding_plus1": 3,
      "binding_minus1": 0
    }
  ],
  "force_close_logged": false,
  "warnings": []
}
```
