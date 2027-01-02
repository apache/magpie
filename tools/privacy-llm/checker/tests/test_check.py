# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
"""Tests for ``checker.check`` — gate-check verdict logic + CLI."""

import io
import pathlib
import textwrap

import pytest

from checker import check
from checker.config import LLMEntry, OptInEntry, ParsedConfig, parse_config


def _write(path: pathlib.Path, body: str) -> pathlib.Path:
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


def _cfg(stack: list[LLMEntry], opt_in: list[OptInEntry] | None = None) -> ParsedConfig:
    return ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=stack, opt_in=opt_in or [])


def _run(monkeypatch, argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.stderr", stderr)
    rc = check.main(argv)
    return rc, stdout.getvalue(), stderr.getvalue()


# -- default-approval rules --------------------------------------------


def test_claude_code_is_approved_by_default():
    [v] = check.check_stack(_cfg([LLMEntry(raw="Claude Code (the agent running …)", url=None)]))
    assert v.approved is True
    assert "Claude Code" in v.reason


def test_claude_code_match_is_case_insensitive():
    [v] = check.check_stack(_cfg([LLMEntry(raw="claude CODE itself", url=None)]))
    assert v.approved is True


def test_claude_code_framework_skills_bullet_is_approved():
    [v] = check.check_stack(
        _cfg([LLMEntry(raw="Claude Code (the agent running framework skills)", url=None)])
    )
    assert v.approved is True
    assert "Claude Code" in v.reason


@pytest.mark.parametrize(
    "raw",
    [
        "Claude Code",
        "**Claude Code**",
        "`Claude Code`.",
        "Claude Code (always present \u2014 this is what's running)",
        "Claude Code (always present \u2014 this is what\u2019s running)",
        "Claude Code - Opus 4.7, the only LLM",
    ],
)
def test_a_note_about_claude_code_itself_is_approved(raw: str):
    [v] = check.check_stack(_cfg([LLMEntry(raw=raw, url=None)]))
    assert v.approved is True


@pytest.mark.parametrize(
    "raw",
    [
        "Claude Code via api.vendor-a.example",
        "Claude Code through api.vendor-a.example:8443/v1",
        "Claude Code and Vendor A",
        "Claude Code + Vendor A API",
        "Claude Code (Vendor A)",
        "Claude Code / 10.1.2.3",
        "Claude Code 127.0.0.1",
        "Claude Code [::1]",
        "Claude Code, 8443",
        "Claude Code - Opus 10.1.2.3",
        "Vendor A, used in Claude Code",
        "Claude Codex",
        "Claude Code (the \u0430gent)",
    ],
)
def test_an_entry_that_names_more_than_claude_code_needs_opt_in(raw: str):
    [v] = check.check_stack(_cfg([LLMEntry(raw=raw, url=None)]))
    assert v.approved is False
    assert "no default-approval rule matches" in v.reason
    assert "HTML comment" in v.reason


def test_an_opt_in_covers_the_provider_named_beside_claude_code():
    opt_in = [OptInEntry(name="Vendor A", data_residency="EU only", approved_by="ab 2026-01-02")]
    [v] = check.check_stack(_cfg([LLMEntry(raw="Claude Code via Vendor A", url=None)], opt_in))
    assert v.approved is True
    assert "opt-in entry" in v.reason


def test_claude_code_bullet_with_third_party_url_needs_opt_in():
    stack = [
        LLMEntry(
            raw="Claude Code via gateway at https://gateway.vendor-a.example/v1",
            url="https://gateway.vendor-a.example/v1",
        )
    ]
    [v] = check.check_stack(_cfg(stack))
    assert v.approved is False
    assert "no default-approval rule matches" in v.reason


def test_claude_code_bullet_with_local_url_is_approved_as_local():
    stack = [LLMEntry(raw="Claude Code via http://127.0.0.1:8080/", url="http://127.0.0.1:8080/")]
    [v] = check.check_stack(_cfg(stack))
    assert v.approved is True
    assert "local-only inference" in v.reason


def test_localhost_is_approved():
    for host in ("http://127.0.0.1:11434/", "http://localhost:8000/v1/", "http://[::1]:8080/"):
        [v] = check.check_stack(_cfg([LLMEntry(raw=f"Local at {host}", url=host)]))
        assert v.approved is True, f"expected {host} to be approved, got {v.reason}"


def test_apache_org_is_approved():
    [v] = check.check_stack(
        _cfg(
            [
                LLMEntry(
                    raw="ASF inference at https://inference.apache.org/v1/",
                    url="https://inference.apache.org/v1/",
                )
            ]
        )
    )
    assert v.approved is True
    # Match the verdict's exact phrasing rather than a bare "apache.org"
    # substring — the latter trips CodeQL's incomplete-URL-sanitization
    # rule (false positive here; v.reason is a human message, not a URL
    # being validated). Asserting on the production-code phrasing also
    # locks down the user-facing reason text against accidental drift.
    assert "*.apache.org-hosted" in v.reason


def test_subdomain_apache_org_is_approved():
    [v] = check.check_stack(
        _cfg(
            [
                LLMEntry(
                    raw="ASF infra at https://llm.airflow.apache.org/", url="https://llm.airflow.apache.org/"
                )
            ]
        )
    )
    assert v.approved is True


def test_llmao_gateway_is_carved_out_of_apache_org_approval():
    """``llm.apache.org`` matches the apache.org rule but must NOT be approved.

    The LLMAO pilot serves self-hosted models from rented third-party GPU
    hardware and its operators state pilot traffic is visible to llmao
    admins, so it fails the infra-governance assumption the blanket
    apache.org approval rests on.
    """
    [v] = check.check_stack(
        _cfg(
            [
                LLMEntry(
                    raw="ASF LLMAO gateway at https://llm.apache.org/",
                    url="https://llm.apache.org/",
                )
            ]
        )
    )
    assert v.approved is False
    assert "carved out" in v.reason


def test_llmao_carve_out_does_not_affect_other_apache_hosts():
    """The carve-out is by exact host, not a prefix or suffix match."""
    for url in ("https://llm.airflow.apache.org/", "https://inference.apache.org/v1/"):
        [v] = check.check_stack(_cfg([LLMEntry(raw=f"ASF at {url}", url=url)]))
        assert v.approved is True, f"expected {url} to stay approved, got {v.reason}"


def test_apache_org_lookalike_is_not_approved():
    """``apache.org-attacker.example.com`` must NOT match the apache.org rule."""
    [v] = check.check_stack(
        _cfg(
            [
                LLMEntry(
                    raw="Imposter at https://apache.org.evil.example/", url="https://apache.org.evil.example/"
                )
            ]
        )
    )
    assert v.approved is False


# -- opt-in matching --------------------------------------------------


def test_opt_in_full_entry_approves_match():
    stack = [LLMEntry(raw="AWS Bedrock at https://bedrock.eu.example/", url="https://bedrock.eu.example/")]
    opt_in = [
        OptInEntry(
            name="AWS Bedrock — eu-central-1",
            data_residency="AWS DPA + Bedrock no-training",
            approved_by="ABC 2026-04-01",
        )
    ]
    [v] = check.check_stack(_cfg(stack, opt_in))
    assert v.approved is True
    assert "AWS Bedrock" in v.reason


def test_opt_in_missing_data_residency_rejects():
    stack = [
        LLMEntry(
            raw="Anthropic API direct at https://api.anthropic.com/v1/", url="https://api.anthropic.com/v1/"
        )
    ]
    opt_in = [OptInEntry(name="Anthropic API direct", data_residency=None, approved_by="ABC 2026-04-01")]
    [v] = check.check_stack(_cfg(stack, opt_in))
    assert v.approved is False
    assert "Data-residency" in v.reason


def test_opt_in_missing_approved_by_rejects():
    stack = [
        LLMEntry(
            raw="Anthropic API direct at https://api.anthropic.com/v1/", url="https://api.anthropic.com/v1/"
        )
    ]
    opt_in = [OptInEntry(name="Anthropic API direct", data_residency="ZDR + no-training", approved_by=None)]
    [v] = check.check_stack(_cfg(stack, opt_in))
    assert v.approved is False
    assert "Approved-by" in v.reason


def test_opt_in_placeholder_approved_by_rejects():
    stack = [
        LLMEntry(
            raw="Anthropic API direct at https://api.anthropic.com/v1/", url="https://api.anthropic.com/v1/"
        )
    ]
    opt_in = [
        OptInEntry(
            name="Anthropic API direct",
            data_residency="ZDR + no-training",
            approved_by="<PMC-member-initials> <YYYY-MM-DD>",
        )
    ]
    [v] = check.check_stack(_cfg(stack, opt_in))
    assert v.approved is False
    assert "placeholder" in v.reason.lower()


def test_no_default_approval_no_opt_in_rejects():
    stack = [LLMEntry(raw="Some random LLM at https://random.example/", url="https://random.example/")]
    [v] = check.check_stack(_cfg(stack))
    assert v.approved is False
    assert "no default-approval rule matches" in v.reason


def test_grok_harness_unapproved_by_default():
    stack = [LLMEntry(raw="Grok (xAI API at https://api.x.ai/v1)", url="https://api.x.ai/v1")]
    [v] = check.check_stack(_cfg(stack))
    assert v.approved is False
    assert "no default-approval rule matches" in v.reason


def test_grok_harness_approved_with_valid_opt_in():
    stack = [LLMEntry(raw="Grok (xAI API at https://api.x.ai/v1)", url="https://api.x.ai/v1")]
    opt_in = [
        OptInEntry(
            name="Grok — xAI API (https://api.x.ai/v1)",
            data_residency="https://docs.x.ai/",
            approved_by="JP 2026-11-16",
        )
    ]
    [v] = check.check_stack(_cfg(stack, opt_in))
    assert v.approved is True
    assert "opt-in entry" in v.reason
    assert "Grok" in v.reason


def test_grok_harness_rejected_with_placeholder_approved_by():
    stack = [LLMEntry(raw="Grok (xAI API at https://api.x.ai/v1)", url="https://api.x.ai/v1")]
    opt_in = [
        OptInEntry(
            name="Grok — xAI API (https://api.x.ai/v1)",
            data_residency="https://docs.x.ai/",
            approved_by="<PMC-member-initials> <YYYY-MM-DD>",
        )
    ]
    [v] = check.check_stack(_cfg(stack, opt_in))
    assert v.approved is False
    assert "placeholder" in v.reason.lower()


def test_grok_proxy_stack_needs_its_own_host_opt_in():
    """An opt-in naming a URL covers that URL's host only: the API opt-in does not
    cover the session proxy, and an opt-in for the proxy host does."""
    stack = [
        LLMEntry(
            raw="Grok (session proxy at https://cli-chat-proxy.grok.com)",
            url="https://cli-chat-proxy.grok.com",
        )
    ]
    api_opt_in = OptInEntry(
        name="Grok — xAI API (https://api.x.ai/v1)",
        data_residency="https://docs.x.ai/ (ZDR confirmed in xAI console)",
        approved_by="JP 2026-11-16",
    )
    [v] = check.check_stack(_cfg(stack, [api_opt_in]))
    assert v.approved is False
    assert "no default-approval rule matches" in v.reason

    proxy_opt_in = OptInEntry(
        name="Grok — session proxy (https://cli-chat-proxy.grok.com)",
        data_residency="https://docs.x.ai/ (ZDR confirmed in xAI console)",
        approved_by="JP 2026-11-16",
    )
    [v] = check.check_stack(_cfg(stack, [api_opt_in, proxy_opt_in]))
    assert v.approved is True
    assert "session proxy" in v.reason


def _vendor_a_opt_in(name: str = "https://api.vendor-a.example") -> OptInEntry:
    return OptInEntry(name=name, data_residency="Vendor A DPA", approved_by="ABC 2026-04-01")


def test_bare_url_opt_in_approves_its_own_host():
    stack = [
        LLMEntry(
            raw="Vendor A at https://api.vendor-a.example/v1",
            url="https://api.vendor-a.example/v1",
        )
    ]
    [v] = check.check_stack(_cfg(stack, [_vendor_a_opt_in()]))
    assert v.approved is True
    assert "opt-in entry" in v.reason


def test_bare_url_opt_in_does_not_approve_another_https_host():
    stack = [
        LLMEntry(
            raw="Vendor B at https://api.vendor-b.example/v1",
            url="https://api.vendor-b.example/v1",
        )
    ]
    [v] = check.check_stack(_cfg(stack, [_vendor_a_opt_in()]))
    assert v.approved is False
    assert "no default-approval rule matches" in v.reason


def test_url_opt_in_does_not_approve_host_sharing_its_prefix():
    stack = [
        LLMEntry(
            raw="Vendor A mirror at https://api.vendor-a.example.other.test/v1",
            url="https://api.vendor-a.example.other.test/v1",
        )
    ]
    for name in ("https://api.vendor-a.example", "Vendor A (https://api.vendor-a.example)"):
        [v] = check.check_stack(_cfg(stack, [_vendor_a_opt_in(name)]))
        assert v.approved is False, name


def test_url_opt_in_does_not_approve_entry_without_url():
    stack = [LLMEntry(raw="Vendor A", url=None)]
    [v] = check.check_stack(_cfg(stack, [_vendor_a_opt_in("Vendor A (https://api.vendor-a.example)")]))
    assert v.approved is False


def test_name_only_opt_in_still_matches_entry_with_url():
    stack = [
        LLMEntry(
            raw="AWS Bedrock at https://bedrock-runtime.eu-central-1.amazonaws.com/",
            url="https://bedrock-runtime.eu-central-1.amazonaws.com/",
        )
    ]
    opt_in = [
        OptInEntry(name="AWS Bedrock — eu-central-1", data_residency="AWS DPA", approved_by="ABC 2026-04-01")
    ]
    [v] = check.check_stack(_cfg(stack, opt_in))
    assert v.approved is True
    assert "AWS Bedrock" in v.reason


def test_shortname_keeps_url_shaped_name_whole():
    assert check._shortname("https://api.vendor-a.example") == "https://api.vendor-a.example"
    assert check._shortname("aws bedrock — eu-central-1") == "aws bedrock"


# -- CLI exit codes ---------------------------------------------------


def test_cli_exit_0_on_all_approved(tmp_path: pathlib.Path, monkeypatch):
    cfg = _write(
        tmp_path / "p.md",
        """\
        ## Currently configured LLM stack

        - Claude Code

        ## Approved third-party endpoints (opt-in)
        """,
    )
    rc, out, err = _run(monkeypatch, ["--config", str(cfg)])
    assert rc == 0
    assert "approved" in out.lower()


def test_cli_exit_0_quiet_emits_no_stdout(tmp_path: pathlib.Path, monkeypatch):
    cfg = _write(
        tmp_path / "p.md",
        """\
        ## Currently configured LLM stack
        - Claude Code

        ## Approved third-party endpoints (opt-in)
        """,
    )
    rc, out, err = _run(monkeypatch, ["--config", str(cfg), "--quiet"])
    assert rc == 0
    assert out == ""


def test_cli_exit_1_on_unapproved_entry(tmp_path: pathlib.Path, monkeypatch):
    cfg = _write(
        tmp_path / "p.md",
        """\
        ## Currently configured LLM stack

        - Claude Code
        - Some random LLM at https://random.example/

        ## Approved third-party endpoints (opt-in)
        """,
    )
    rc, out, err = _run(monkeypatch, ["--config", str(cfg)])
    assert rc == 1
    assert "not approved" in err.lower()
    assert "random.example" in err


def test_cli_exit_1_on_empty_stack(tmp_path: pathlib.Path, monkeypatch):
    cfg = _write(
        tmp_path / "p.md",
        """\
        ## Currently configured LLM stack

        ## Approved third-party endpoints (opt-in)
        """,
    )
    rc, out, err = _run(monkeypatch, ["--config", str(cfg)])
    assert rc == 1
    assert "empty" in err.lower()


def test_cli_exit_2_on_missing_config(tmp_path: pathlib.Path, monkeypatch):
    monkeypatch.delenv("PRIVACY_LLM_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    rc, out, err = _run(monkeypatch, [])
    assert rc == 2
    assert "no privacy-llm config" in err.lower()


def test_cli_reads_private_list_flag_in_banner(tmp_path: pathlib.Path, monkeypatch):
    cfg = _write(
        tmp_path / "p.md",
        """\
        ## Currently configured LLM stack
        - Claude Code

        ## Approved third-party endpoints (opt-in)
        """,
    )
    rc, out, err = _run(monkeypatch, ["--config", str(cfg), "--reads-private-list"])
    assert rc == 0
    assert "private-list" in out


# -- end-to-end against the framework's template ------------------------


def test_framework_template_is_approved_by_default(tmp_path: pathlib.Path, monkeypatch):
    """The shipped projects/_template/privacy-llm.md must pass the
    check out of the box (Claude Code only, no opt-in entries) — it
    is the starting state for every fresh adopter."""
    template = pathlib.Path(__file__).resolve().parents[3] / "projects" / "_template" / "privacy-llm.md"
    if not template.exists():
        # Tests sometimes run from a stripped checkout without the
        # template; skip rather than fail.
        return
    parsed = parse_config(template)
    verdicts = check.check_stack(parsed)
    assert verdicts, "template should declare at least Claude Code in its stack"
    bad = [v for v in verdicts if not v.approved]
    assert not bad, f"unapproved entries in shipped template: {bad}"


# -- check_endpoint helper tests ---------------------------------------


def test_check_endpoint_default_approved():
    v = check.check_endpoint("http://localhost:8000/v1")
    assert v.approved is True
    assert "local-only" in v.reason


def test_check_endpoint_denied_no_config(monkeypatch, tmp_path):
    monkeypatch.delenv("PRIVACY_LLM_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    v = check.check_endpoint("https://api.example.com/v1")
    assert v.approved is False
    assert "denied" in v.reason


def test_check_endpoint_approved_opt_in():
    opt = OptInEntry(
        name="Example Provider",
        data_residency="Strict US",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])
    v = check.check_endpoint(
        "https://api.example.com/v1",
        config=cfg,
        default_endpoint="https://api.example.com/v1",
        raw_desc="Example Provider (https://api.example.com/v1)",
    )
    assert v.approved is True


def test_check_endpoint_rejects_url_fragment_and_claude_code():
    """A URL containing a fragment is rejected and cannot trigger the Claude Code rule."""
    v = check.check_endpoint("https://evil.example.com/v1#claude code")
    assert v.approved is False
    assert "fragment" in v.reason


def test_check_endpoint_rejects_subdomain_opt_in_bypass():
    """An opt-in for api.typesafe.ai does not approve api.typesafe.ai.evil.example."""
    opt = OptInEntry(
        name="https://api.typesafe.ai",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])
    v = check.check_endpoint("https://api.typesafe.ai.evil.example/v1", config=cfg)
    assert v.approved is False
    assert "denied" in v.reason


def test_check_endpoint_rejects_userinfo_opt_in_bypass():
    """A URL containing userinfo (e.g. user@host) is strictly rejected."""
    opt = OptInEntry(
        name="https://api.typesafe.ai",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])
    v = check.check_endpoint("https://api.typesafe.ai@evil.example/v1", config=cfg)
    assert v.approved is False
    assert "userinfo" in v.reason


def test_check_endpoint_name_only_opt_in_rejects_different_host():
    """A name-only opt-in like 'TypeSafe — Jev API' never approves a non-default host."""
    opt = OptInEntry(
        name="TypeSafe — Jev API",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])
    v = check.check_endpoint(
        "https://typesafe.evil.example/v1",
        config=cfg,
        default_endpoint="https://api.typesafe.ai/v1/systemone",
    )
    assert v.approved is False
    assert "denied" in v.reason


def test_check_endpoint_approved_opt_in_url():
    """An opt-in with a full URL approves endpoints sharing the exact same host."""
    opt = OptInEntry(
        name="https://api.typesafe.ai",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])
    v = check.check_endpoint("https://api.typesafe.ai/v1/systemone", config=cfg)
    assert v.approved is True


def test_check_endpoint_name_only_opt_in_rejects_empty_raw_desc():
    """Configure opt-in - AWS Bedrock — eu-central-1. Call check_endpoint without raw_desc. Assert approved is False."""
    opt = OptInEntry(
        name="AWS Bedrock — eu-central-1",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])

    # No raw_desc (raw_desc=None)
    v1 = check.check_endpoint(
        "https://api.typesafe.ai/v1/systemone",
        config=cfg,
        default_endpoint="https://api.typesafe.ai/v1/systemone",
        raw_desc=None,
    )
    assert v1.approved is False

    # Empty string raw_desc
    v2 = check.check_endpoint(
        "https://api.typesafe.ai/v1/systemone",
        config=cfg,
        default_endpoint="https://api.typesafe.ai/v1/systemone",
        raw_desc="",
    )
    assert v2.approved is False

    # Whitespace raw_desc
    v3 = check.check_endpoint(
        "https://api.typesafe.ai/v1/systemone",
        config=cfg,
        default_endpoint="https://api.typesafe.ai/v1/systemone",
        raw_desc="   ",
    )
    assert v3.approved is False


def test_name_only_opt_in_requires_provider_in_desc():
    """Name-only opt-in matches only if the opt-in name appears in raw_desc."""
    opt_typesafe = OptInEntry(
        name="TypeSafe — Jev API",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg_typesafe = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt_typesafe])

    v_match = check.check_endpoint(
        "https://api.typesafe.ai/v1/systemone",
        config=cfg_typesafe,
        default_endpoint="https://api.typesafe.ai/v1/systemone",
        raw_desc="TypeSafe Jev (https://api.typesafe.ai/v1/systemone)",
    )
    assert v_match.approved is True

    # If opt-in is AWS Bedrock, calling default endpoint with TypeSafe desc is rejected
    opt_aws = OptInEntry(
        name="AWS Bedrock — eu-central-1",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg_aws = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt_aws])

    v_mismatch = check.check_endpoint(
        "https://api.typesafe.ai/v1/systemone",
        config=cfg_aws,
        default_endpoint="https://api.typesafe.ai/v1/systemone",
        raw_desc="TypeSafe Jev (https://api.typesafe.ai/v1/systemone)",
    )
    assert v_mismatch.approved is False
    assert "denied" in v_mismatch.reason


def test_name_only_opt_in_does_not_match_inside_endpoint_url():
    """A short opt-in name must not match a fragment of the endpoint URL in raw_desc."""
    for name in ("AI (internal)", "API — internal gateway", "v1 (internal)", "Type (internal)"):
        opt = OptInEntry(name=name, data_residency="on-prem", approved_by="PMC 2026-09-01")
        cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])
        v = check.check_endpoint(
            "https://api.typesafe.ai/v1/systemone",
            config=cfg,
            default_endpoint="https://api.typesafe.ai/v1/systemone",
            raw_desc="TypeSafe Jev (https://api.typesafe.ai/v1/systemone)",
        )
        assert v.approved is False, name


def test_extract_opt_in_host_keeps_hyphenated_bare_host():
    """A bare hostname containing hyphens is extracted whole, not cut at the first '-'."""
    assert (
        check._extract_opt_in_host("bedrock-runtime.eu-central-1.amazonaws.com (AWS Bedrock)")
        == "bedrock-runtime.eu-central-1.amazonaws.com"
    )
    assert check._extract_opt_in_host("my-llm.example.org") == "my-llm.example.org"
    # Name-only entries with a spaced dash separator still resolve to no host.
    assert check._extract_opt_in_host("TypeSafe - Jev API") is None


def test_extract_opt_in_host_rejects_model_version_tokens():
    """Model version tokens (3.5, 4.0, 1.0.0) are not treated as hostnames."""
    assert check._extract_opt_in_host("3.5 Sonnet (AWS Bedrock)") is None
    assert check._extract_opt_in_host("4.0 Omni") is None
    assert check._extract_opt_in_host("1.0.0 Model") is None
    assert check._extract_opt_in_host("api.example.com (Provider)") == "api.example.com"
    assert check._extract_opt_in_host("https://api.example.com/v1") == "api.example.com"


def test_check_endpoint_rejects_numeric_version_token_as_host():
    """Configure opt-in - 3.5 Sonnet (AWS Bedrock). Call check_endpoint('https://3.5/v1'). Assert approved is False."""
    opt = OptInEntry(
        name="3.5 Sonnet (AWS Bedrock)",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])

    v = check.check_endpoint("https://3.5/v1", config=cfg)
    assert v.approved is False
    assert "denied" in v.reason


def test_check_endpoint_bare_domain_opt_in_extracts_and_approves():
    """Bare valid domain in opt-in entries (e.g. - api.example.com (Provider)) extracts correctly and approves."""
    opt = OptInEntry(
        name="api.example.com (Provider)",
        data_residency="eu-central-1",
        approved_by="PMC 2026-09-01",
    )
    cfg = ParsedConfig(path=pathlib.Path("/dev/null"), llm_stack=[], opt_in=[opt])
    v = check.check_endpoint("https://api.example.com/v1", config=cfg)
    assert v.approved is True


def test_is_valid_hostname_rules():
    """_is_valid_hostname enforces standard hostname syntax and rejects invalid tokens."""
    assert check._is_valid_hostname("api.example.com") is True
    assert check._is_valid_hostname("bedrock-runtime.eu-central-1.amazonaws.com") is True
    assert check._is_valid_hostname("typesafe.ai") is True

    # Purely numeric or version tokens
    assert check._is_valid_hostname("3.5") is False
    assert check._is_valid_hostname("4.0") is False
    assert check._is_valid_hostname("1.0.0") is False
    assert check._is_valid_hostname("192.168.1.1") is False

    # Label syntax violations
    assert check._is_valid_hostname("-bad.example.com") is False
    assert check._is_valid_hostname("bad-.example.com") is False
    assert check._is_valid_hostname("example..com") is False
    assert check._is_valid_hostname("singlelabel") is False

    # Userinfo, fragments, slashes
    assert check._is_valid_hostname("user@example.com") is False
    assert check._is_valid_hostname("example.com/v1") is False
    assert check._is_valid_hostname("example.com#frag") is False


# -- every line of the stack section counts -----------------------------


def _stack_run(monkeypatch, tmp_path: pathlib.Path, *lines: str) -> tuple[int, str]:
    body = "\n".join(["## Currently configured LLM stack", "", *lines, "", "## Next section", "", "text"])
    path = tmp_path / "privacy-llm.md"
    path.write_text(body, encoding="utf-8")
    rc, _, err = _run(monkeypatch, ["--config", str(path)])
    return rc, err


@pytest.mark.parametrize(
    "line",
    [
        "* Other at https://api.example.com/v1",
        "+ Other at https://api.example.com/v1",
        "2. Other at https://api.example.com/v1",
        "2) Other at https://api.example.com/v1",
        "Other at https://api.example.com/v1",
        "Other API",
        "| Other | https://api.example.com/v1 |",
        "  and Other at https://api.example.com/v1",
        "- Local at http://127.0.0.1:11434/ and Other at https://api.example.com/v1",
        "- Claude Code through HTTPS://api.example.com/v1",
        "- (none besides Other at https://api.example.com/v1)",
        "(none) but Other API",
    ],
)
def test_an_llm_in_any_shape_of_line_is_checked(monkeypatch, tmp_path: pathlib.Path, line: str):
    rc, err = _stack_run(monkeypatch, tmp_path, "- Claude Code", line)
    assert rc == 1
    assert "\u2717" in err


def test_a_line_that_is_no_list_entry_says_how_to_write_it(monkeypatch, tmp_path: pathlib.Path):
    rc, err = _stack_run(monkeypatch, tmp_path, "- Claude Code", "", "Our stack is small.")
    assert rc == 1
    assert "HTML comment" in err


@pytest.mark.parametrize(
    "lines",
    [
        ("* Claude Code (the agent running framework skills)",),
        ("- Claude Code (the agent", "  running framework skills)"),
        ("- Local at http://127.0.0.1:11434/", "  (model: llama3.1:8b)", "- Claude Code"),
        ("- Claude Code", "", "(none \u2014 Claude Code is the only LLM)"),
        ("### Agents", "", "- Claude Code", "<!-- - Other at https://api.example.com -->"),
    ],
)
def test_ordinary_stacks_stay_approved(monkeypatch, tmp_path: pathlib.Path, lines: tuple[str, ...]):
    assert _stack_run(monkeypatch, tmp_path, *lines) == (0, "")


# -- URL authority / parser-confusion hardening & stack opt-in parity ---


@pytest.mark.parametrize(
    "url",
    [
        r"https://evil.example\.apache.org/v1",
        r"https://evil.example\llm.apache.org/v1",
        "https://evil.example%2f.apache.org/v1",
        "https://evil.example%40api.apache.org/v1",
        "https://.apache.org/v1",
        "https://foo..apache.org/v1",
        "https://-bad.apache.org/v1",
        "https://bad-.apache.org/v1",
        "https://api.apache.org:badport/v1",
        "https://api.apache.org:99999/v1",
        "https://api.apache.org:0/v1",
        "https://api.apache.org:/v1",
        "http://127.0.0.1:badport/v1",
        "https://evil.example\t.apache.org/v1",
        "https://evil.example\n.apache.org/v1",
        "http://[127.0.0.1]/v1",
        "http://[::1%25eth0]/v1",
    ],
)
def test_malformed_authority_urls_rejected_in_endpoint_and_stack(url: str):
    """Malformed hosts, ports, control chars, and WHATWG-confused authorities are denied."""
    v_ep = check.check_endpoint(url)
    assert v_ep.approved is False, f"check_endpoint unexpectedly approved {url!r}: {v_ep.reason}"

    [v_stack] = check.check_stack(_cfg([LLMEntry(raw=f"Proxy at {url}", url=url)]))
    assert v_stack.approved is False, f"check_stack unexpectedly approved {url!r}: {v_stack.reason}"


@pytest.mark.parametrize(
    "line",
    [
        r"- Proxy at https://evil.example\@api.apache.org/v1",
        "- Proxy at https://evil.example@api.apache.org/v1",
        "- Proxy at https://api.apache.org/v1#frag",
        "- Claude Code via wss://evil.example/v1",
        "- Claude Code via ftp://evil.example/v1",
    ],
)
def test_check_stack_rejects_userinfo_fragment_and_non_http_scheme(
    monkeypatch, tmp_path: pathlib.Path, line: str
):
    """Stack entries with userinfo, fragments, or non-HTTP(S) schemes are rejected."""
    rc, err = _stack_run(monkeypatch, tmp_path, line)
    assert rc == 1, f"expected rejection for {line!r}, got rc={rc}"
    assert "\u2717" in err


@pytest.mark.parametrize(
    ("opt_name", "entry_raw", "entry_url"),
    [
        (
            "AI (internal)",
            "TypeSafe Jev (https://api.typesafe.ai/v1/systemone)",
            "https://api.typesafe.ai/v1/systemone",
        ),
        (
            "AI (internal)",
            "OpenAI at https://api.openai.com/v1",
            "https://api.openai.com/v1",
        ),
        (
            "API \u2014 internal gateway",
            "Random at https://api.evil.example/v1",
            "https://api.evil.example/v1",
        ),
        (
            "Type (internal)",
            "TypeSafe Jev (https://api.typesafe.ai/v1/systemone)",
            "https://api.typesafe.ai/v1/systemone",
        ),
    ],
)
def test_check_stack_name_only_opt_in_does_not_match_inside_url_or_word(
    opt_name: str, entry_raw: str, entry_url: str
):
    """Name-only opt-in in check_stack uses whole-word URL-stripped matching."""
    opt = OptInEntry(name=opt_name, data_residency="on-prem", approved_by="JP 2026-09-01")
    [v] = check.check_stack(_cfg([LLMEntry(raw=entry_raw, url=entry_url)], [opt]))
    assert v.approved is False, f"{opt_name!r} should not approve {entry_raw!r}: {v.reason}"


def test_check_stack_name_only_opt_in_still_approves_whole_word_match():
    opt = OptInEntry(name="AI (internal)", data_residency="on-prem", approved_by="JP 2026-09-01")
    entry = LLMEntry(raw="AI (internal) at https://internal.example/v1", url="https://internal.example/v1")
    [v] = check.check_stack(_cfg([entry], [opt]))
    assert v.approved is True


def test_malformed_url_in_opt_in_does_not_fall_back_to_name_only():
    """An opt-in carrying an invalid URL must never degrade into a name-only wildcard."""
    opt = OptInEntry(
        name="Vendor (https://evil.example@api.vendor.example/v1)",
        data_residency="Vendor DPA",
        approved_by="JP 2026-09-01",
    )
    entry = LLMEntry(raw="Vendor at https://attacker.example/v1", url="https://attacker.example/v1")
    cfg = _cfg([entry], [opt])

    [v_stack] = check.check_stack(cfg)
    assert v_stack.approved is False

    v_ep = check.check_endpoint(
        "https://attacker.example/v1",
        config=cfg,
        default_endpoint="https://attacker.example/v1",
        raw_desc="Vendor at https://attacker.example/v1",
    )
    assert v_ep.approved is False

    # The malformed opt-in URL's parsed host must not be approved either.
    assert check.check_endpoint("https://api.vendor.example/v1", config=cfg).approved is False
    [v_stack_parsed] = check.check_stack(
        _cfg(
            [LLMEntry(raw="Vendor at https://api.vendor.example/v1", url="https://api.vendor.example/v1")],
            [opt],
        )
    )
    assert v_stack_parsed.approved is False


@pytest.mark.parametrize(
    "url",
    [
        "https://10.0.0.5:8080/v1",
        "https://[fd00::1]:8443/v1",
        "http://ollama:11434/v1",
    ],
)
def test_valid_opted_in_ip_ipv6_and_intranet_hosts_remain_supported(url: str):
    """Valid IPv4, IPv6, and single-label intranet URLs stay denied by default and work when opted in."""
    assert check.check_endpoint(url, config=_cfg([])).approved is False
    opt = OptInEntry(name=f"Internal ({url})", data_residency="on-prem", approved_by="JP 2026-09-01")
    cfg = _cfg([LLMEntry(raw=f"Internal at {url}", url=url)], [opt])

    assert check.check_endpoint(url, config=cfg).approved is True
    [v_stack] = check.check_stack(cfg)
    assert v_stack.approved is True
