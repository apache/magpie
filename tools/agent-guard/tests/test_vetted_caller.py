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

"""The vetted-ops-caller rule: a ``vetted-op*`` launch must pass the running
skill's own ``--caller`` (#2124). Transcripts here are synthetic, in the shape
Claude Code and Codex write: one JSON object per line."""

import io
import json
from pathlib import Path

import pytest

import agent_guard
from agent_guard.harnesses import codex

LAUNCH = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op --caller {caller} issue-add-label 1 x"


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch):
    for name in ("MAGPIE_GUARD_OFF", agent_guard.CALLER_OVERRIDE_ENV):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def skills(monkeypatch, tmp_path):
    """Two skills of one plugin, each naming its own caller in its docs."""
    plugin = tmp_path / "plugins" / "magpie-security" / "skills"
    for name, caller in (
        ("issue-sync", "security-issue-sync"),
        ("cve-allocate", "security-cve-allocate"),
        ("issue-fix", "security-issue-fix"),
    ):
        d = plugin / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\n\nSee steps.md.\n")
        (d / "steps.md").write_text(f"Run `vetted-op --caller {caller} issue-add-label <n> <label>`.\n")
    quiet = plugin / "no-vetted-ops"
    quiet.mkdir()
    (quiet / "SKILL.md").write_text("---\nname: no-vetted-ops\n---\n")
    dirs = [("magpie-security", d) for d in sorted(plugin.iterdir())]
    links = tmp_path / "skills"
    links.mkdir()
    (links / "security-issue-sync").symlink_to(plugin / "issue-sync")
    dirs.append(("", links / "security-issue-sync"))
    monkeypatch.setattr(agent_guard, "_skill_dirs", lambda: dirs)
    agent_guard._skill_callers.cache_clear()
    yield
    agent_guard._skill_callers.cache_clear()


def skill_call(name):
    return {
        "type": "assistant",
        "isSidechain": False,
        "message": {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Running it."},
                {"type": "tool_use", "id": "toolu_1", "name": "Skill", "input": {"skill": name}},
            ],
        },
    }


def slash(name, message_first=True):
    # Claude Code writes <command-message> before <command-name>.
    name_tag = f"<command-name>/{name}</command-name>"
    message_tag = f"<command-message>{name}</command-message>"
    tags = [message_tag, name_tag] if message_first else [name_tag, message_tag]
    content = "\n".join([*tags, "<command-args></command-args>"])
    return {"type": "user", "message": {"role": "user", "content": content}}


def prompt(text="go on"):
    return {"type": "user", "message": {"role": "user", "content": text}}


def codex_message(text):
    return {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": text}],
        },
    }


def codex_skill(name):
    return codex_message(
        f"<skill>\n<name>{name}</name>\n<path>/skills/{name}/SKILL.md</path>\nbody\n</skill>"
    )


def tool_result():
    return {
        "type": "user",
        "message": {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "ok"}],
        },
    }


def write(path: Path, *entries, raw: str = "") -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries) + raw)
    return str(path)


def check(transcript, caller):
    return agent_guard.dispatch(LAUNCH.format(caller=caller), transcript_path=transcript)


def test_another_skills_caller_is_refused(skills, tmp_path):
    # A borrow no skill documents: issue-fix never runs cve-allocate, so
    # cve-allocate's caller is not issue-fix's to pass (#2124).
    t = write(tmp_path / "s.jsonl", skill_call("magpie-security:issue-fix"))
    reason = check(t, "security-cve-allocate")
    assert reason and "agent-guard[vetted-ops-caller]" in reason
    assert "`magpie-security:issue-fix`" in reason
    assert "`security-issue-fix`" in reason
    assert "--caller security-cve-allocate" in reason


def test_cve_allocate_hands_off_to_sync_through_the_skill_tool(skills, tmp_path):
    # cve-allocate Step 6 invokes issue-sync after its apply loop; sync's
    # writes pass its own caller, and cve-allocate's recap may still write.
    t = write(
        tmp_path / "s.jsonl",
        slash("magpie-security:cve-allocate"),
        tool_result(),
        prompt("all"),
        skill_call("magpie-security:issue-sync"),
        tool_result(),
        prompt("1,2"),
    )
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate") is None
    assert check(t, "security-issue-fix")


def test_issue_fix_hands_off_to_sync_through_the_skill_tool(skills, tmp_path):
    # issue-fix Step 1 invokes issue-sync before it writes anything itself.
    t = write(
        tmp_path / "s.jsonl",
        slash("magpie-security:issue-fix"),
        skill_call("magpie-security:issue-sync"),
        tool_result(),
        prompt("yes, apply"),
    )
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-issue-fix") is None
    assert check(t, "security-cve-allocate")


def test_a_hand_off_without_the_skill_call_is_refused(skills, tmp_path):
    # Running sync's steps inline leaves no trace of sync in the transcript.
    t = write(tmp_path / "s.jsonl", slash("magpie-security:cve-allocate"), tool_result())
    assert check(t, "security-issue-sync")


def test_the_skills_own_caller_is_allowed(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("magpie-security:cve-allocate"))
    assert check(t, "security-cve-allocate") is None


def test_maintainer_publish_is_allowed_during_a_skill_run(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("magpie-security:cve-allocate"))
    assert check(t, "maintainer-publish") is None
    assert check(t, "security-issue-sync")


@pytest.mark.parametrize("name", ["issue-sync", "magpie-security:issue-sync"])
def test_a_skill_is_known_bare_and_by_plugin(skills, tmp_path, name):
    t = write(tmp_path / "s.jsonl", skill_call(name))
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_the_equals_form_is_read(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("issue-sync"))
    command = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller=security-cve-allocate pr-view 1"
    assert agent_guard.dispatch(command, transcript_path=t)


@pytest.mark.parametrize(
    "entry",
    ["vetted-op-tracker-batch", "vetted-op-tracker-batch-unprompted", "vetted-op-git", "vetted-op-cloud"],
)
def test_every_vetted_op_entry_point_is_checked(skills, tmp_path, entry):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"))
    command = f"~/.claude/magpie/vetted-ops/launcher/vetted-op {entry} --caller security-issue-sync x"
    assert agent_guard.dispatch(command, transcript_path=t)
    assert (
        agent_guard.dispatch(
            command.replace("security-issue-sync", "security-cve-allocate"), transcript_path=t
        )
        is None
    )


def test_an_outer_skill_keeps_its_caller_across_a_long_run(skills, tmp_path):
    # issue-fix easily passes many prompts before its Step 10 write, and may
    # re-run issue-sync late in the run.
    turns = [prompt(f"step {i}") for i in range(11)]
    t = write(tmp_path / "s.jsonl", skill_call("issue-fix"), *turns, skill_call("issue-sync"), tool_result())
    assert check(t, "security-issue-fix") is None
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_a_slash_command_ends_the_earlier_skills(skills, tmp_path):
    t = write(
        tmp_path / "s.jsonl",
        skill_call("issue-sync"),
        prompt("thanks"),
        slash("magpie-security:cve-allocate"),
        prompt("go on"),
    )
    assert check(t, "security-cve-allocate") is None
    assert check(t, "security-issue-sync")


def test_an_outer_skill_keeps_its_caller_after_the_user_confirms_the_inner_one(skills, tmp_path):
    # issue-fix runs issue-sync, the user confirms its corrections in a chat
    # reply, and issue-fix carries on with its own writes.
    t = write(
        tmp_path / "s.jsonl",
        skill_call("issue-fix"),
        tool_result(),
        skill_call("issue-sync"),
        tool_result(),
        prompt("yes, apply"),
    )
    assert check(t, "security-issue-fix") is None
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_an_outer_skill_keeps_its_caller_after_running_another(skills, tmp_path):
    # security-issue-fix runs security-issue-sync first, then carries on with
    # its own writes.
    t = write(
        tmp_path / "s.jsonl",
        prompt("fix issue 12"),
        skill_call("issue-fix"),
        tool_result(),
        skill_call("issue-sync"),
        tool_result(),
    )
    assert check(t, "security-issue-fix") is None
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_a_skill_keeps_its_caller_across_the_users_answers(skills, tmp_path):
    # The user answers a question the skill asked: the skill is still running.
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), tool_result(), prompt("yes, go ahead"))
    assert check(t, "security-cve-allocate") is None
    assert check(t, "security-issue-sync")


def test_a_tool_result_does_not_start_a_turn(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("issue-fix"), tool_result(), skill_call("issue-sync"))
    assert check(t, "security-issue-fix") is None


def test_a_slash_command_starts_a_turn_with_its_skill(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), slash("magpie-security:issue-sync"))
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_an_unknown_skill_in_the_turn_allows(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), skill_call("someone-elses:skill"))
    assert check(t, "security-issue-sync") is None


def test_a_skill_is_known_by_its_magpie_link_name(skills, tmp_path):
    # Snapshot and self-adoption installs expose skills as .claude/skills/magpie-<link>.
    t = write(tmp_path / "s.jsonl", skill_call("magpie-security-issue-sync"))
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_a_repeated_bookkeeping_copy_is_not_an_invocation(skills, tmp_path):
    # Claude Code repeats a tool call in entries of other types; only the
    # assistant entry is the call.
    blob = {"type": "api-request-blob", "message": skill_call("issue-sync")["message"]}
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), blob)
    assert check(t, "security-cve-allocate") is None


def test_a_slash_command_naming_a_skill_counts(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), slash("magpie-security:issue-sync"))
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


@pytest.mark.parametrize("message_first", [True, False])
def test_a_slash_command_counts_with_its_tags_in_either_order(skills, tmp_path, message_first):
    t = write(tmp_path / "s.jsonl", slash("magpie-security:cve-allocate", message_first))
    assert check(t, "security-cve-allocate") is None
    assert check(t, "security-issue-sync")


def test_a_prompt_quoting_a_command_message_tag_is_not_an_invocation(skills, tmp_path):
    quoted = {
        "type": "user",
        "message": {
            "content": "<command-message>x</command-message> what does <command-name>/issue-sync</command-name> do?"
        },
    }
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), quoted)
    assert check(t, "security-issue-sync")


def test_a_builtin_slash_command_does_not_end_the_skill(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), slash("model"))
    assert check(t, "security-issue-sync")


def test_a_prompt_quoting_a_command_tag_is_not_an_invocation(skills, tmp_path):
    quoted = {
        "type": "user",
        "message": {"content": "what does <command-name>/issue-sync</command-name> do?"},
    }
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), quoted)
    assert check(t, "security-issue-sync")


@pytest.mark.parametrize(
    "transcript",
    [None, "", "/nonexistent/session.jsonl"],
)
def test_no_readable_transcript_allows(skills, transcript):
    assert check(transcript, "anything") is None


def test_no_skill_invoked_allows(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", {"type": "user", "message": {"content": "hi"}})
    assert check(t, "security-issue-sync") is None


def test_an_unknown_skill_allows(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("some-other-plugin:thing"))
    assert check(t, "security-issue-sync") is None


def test_a_skill_naming_no_caller_allows(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("no-vetted-ops"))
    assert check(t, "security-issue-sync") is None


def test_malformed_lines_are_skipped(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), raw='{"Skill" not json\n[1, 2]\n')
    assert check(t, "security-issue-sync")


def test_a_subagent_reads_its_parent_session(skills, tmp_path):
    # A gatherer subagent passes its parent skill's caller; its own transcript
    # has no skill invocation, its parent session's does.
    write(tmp_path / "proj" / "abc.jsonl", skill_call("issue-sync"))
    sub = write(
        tmp_path / "proj" / "abc" / "subagents" / "agent-1.jsonl",
        {"type": "user", "message": {"content": "go"}},
    )
    assert check(sub, "security-issue-sync") is None
    assert check(sub, "security-cve-allocate")


def test_other_launches_are_not_checked(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"))
    review = "uvx --from ~/.claude/magpie/adversarial-review adversarial-review detect --caller x"
    assert agent_guard.dispatch(review, transcript_path=t) is None
    assert agent_guard.dispatch("gh issue view 1", transcript_path=t) is None


def test_the_hook_environment_override_allows(skills, tmp_path, monkeypatch):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"))
    monkeypatch.setenv(agent_guard.CALLER_OVERRIDE_ENV, "1")
    assert check(t, "security-issue-sync") is None


def test_an_inline_override_does_not_allow(skills, tmp_path):
    # Written on the command line, the override would be the agent's own choice,
    # the very borrowing the rule stops.
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"))
    command = f"{agent_guard.CALLER_OVERRIDE_ENV}=1 " + LAUNCH.format(caller="security-issue-sync")
    assert agent_guard.dispatch(command, transcript_path=t)


class _Stdin(io.StringIO):
    pass


def test_claude_hook_passes_its_transcript(skills, tmp_path, monkeypatch, capsys):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"))
    event = {
        "tool_name": "Bash",
        "transcript_path": t,
        "tool_input": {"command": LAUNCH.format(caller="security-issue-sync")},
    }
    monkeypatch.setattr("sys.stdin", _Stdin(json.dumps(event)))
    assert agent_guard.main() == 0
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "vetted-ops-caller" in out["permissionDecisionReason"]


def test_codex_skill_caller_is_enforced(skills, tmp_path, capsys):
    # Codex injects an explicit skill's instructions as a <skill> user message.
    t = write(tmp_path / "s.jsonl", codex_message("$issue-sync"), codex_skill("issue-sync"))
    assert check(t, "security-cve-allocate")
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "transcript_path": t,
        "tool_input": {"command": LAUNCH.format(caller="security-cve-allocate")},
    }
    assert codex.codex_event(event) == 0
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "vetted-ops-caller" in out["permissionDecisionReason"]


def test_codex_skills_own_caller_is_allowed(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", codex_message("$issue-sync"), codex_skill("issue-sync"))
    assert check(t, "security-issue-sync") is None


def test_a_new_codex_skill_replaces_the_earlier_one(skills, tmp_path):
    t = write(
        tmp_path / "s.jsonl",
        codex_message("$issue-sync"),
        codex_skill("issue-sync"),
        codex_message("$cve-allocate"),
        codex_skill("cve-allocate"),
    )
    assert check(t, "security-cve-allocate") is None
    assert check(t, "security-issue-sync")


def test_a_codex_skill_stays_running_after_the_users_answer(skills, tmp_path):
    t = write(
        tmp_path / "s.jsonl",
        codex_message("$issue-sync"),
        codex_skill("issue-sync"),
        codex_message("yes, apply"),
    )
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_codex_skills_selected_together_both_count(skills, tmp_path):
    t = write(
        tmp_path / "s.jsonl",
        codex_message("$issue-sync $cve-allocate"),
        codex_skill("issue-sync"),
        codex_skill("cve-allocate"),
    )
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate") is None
    assert check(t, "security-issue-fix")


def test_a_codex_skill_block_in_an_assistant_message_is_not_an_invocation(skills, tmp_path):
    quoted = codex_skill("cve-allocate")
    quoted["payload"]["role"] = "assistant"
    t = write(tmp_path / "s.jsonl", codex_message("$issue-sync"), codex_skill("issue-sync"), quoted)
    assert check(t, "security-issue-sync") is None
    assert check(t, "security-cve-allocate")


def test_an_implicit_codex_skill_after_an_explicit_one_uses_the_explicit_callers(skills, tmp_path):
    implicit = codex_skill("cve-allocate")
    implicit["payload"]["role"] = "assistant"
    t = write(
        tmp_path / "s.jsonl",
        codex_message("$issue-sync"),
        codex_skill("issue-sync"),
        implicit,
    )
    reason = check(t, "security-cve-allocate")
    assert reason
    assert "`issue-sync`" in reason
    assert "`$name`" in reason


def test_a_codex_hint_is_not_shown_for_a_claude_transcript(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("magpie-security:issue-sync"))
    reason = check(t, "security-cve-allocate")
    assert reason and "$name" not in reason


def test_the_shipped_skills_name_their_own_callers(tmp_path):
    # Against the real skill tree this engine runs from: the #2124 case.
    if agent_guard.framework_root() is None:
        pytest.skip("not running from a framework tree")
    assert agent_guard._skill_callers("magpie-security:cve-allocate") == {"security-cve-allocate"}
    assert agent_guard._skill_callers("magpie-security:issue-sync") == {"security-issue-sync"}
    assert agent_guard._skill_callers("magpie-security-issue-sync") == {"security-issue-sync"}
    t = write(tmp_path / "s.jsonl", skill_call("magpie-security:issue-fix"))
    assert check(t, "security-cve-allocate")
    assert check(t, "security-issue-fix") is None


def test_the_shipped_bulk_sync_subagents_read_under_syncs_own_caller(tmp_path):
    # The bulk-mode brief tells each subagent to read under issue-sync's own
    # caller, which the guard lets through from a subagent of an issue-sync
    # run; a caller named for the subagent is not one the skill's files name.
    root = agent_guard.framework_root()
    if root is None:
        pytest.skip("not running from a framework tree")
    doc = (Path(root) / "plugins" / "magpie-security" / "skills" / "issue-sync" / "bulk-mode.md").read_text(
        encoding="utf-8"
    )
    assert "Pass `--caller security-issue-sync`" in doc
    write(tmp_path / "proj" / "abc.jsonl", skill_call("magpie-security:issue-sync"))
    sub = write(
        tmp_path / "proj" / "abc" / "subagents" / "agent-1.jsonl",
        {"type": "user", "message": {"content": "gather one tracker"}},
    )
    read = "~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller {caller} issue-view 1"
    assert agent_guard.dispatch(read.format(caller="security-issue-sync"), transcript_path=sub) is None
    assert agent_guard.dispatch(read.format(caller="security-issue-sync-gatherer"), transcript_path=sub)


@pytest.mark.parametrize("skill", ["cve-allocate", "issue-fix"])
def test_the_shipped_hand_offs_to_sync_are_skill_calls(tmp_path, skill):
    # The two skills that run issue-sync mid-run name the Skill call the guard
    # reads, and that call lets sync's own caller through.
    root = agent_guard.framework_root()
    if root is None:
        pytest.skip("not running from a framework tree")
    # The whole skill: a step can live in a sibling file behind a pointer.
    skill_dir = Path(root) / "plugins" / "magpie-security" / "skills" / skill
    doc = "\n".join(p.read_text(encoding="utf-8") for p in sorted(skill_dir.rglob("*.md")))
    assert "through the `Skill` tool as `magpie-security:issue-sync`" in doc
    # Naming sync's caller in the skill's own files would make it the skill's.
    assert agent_guard._skill_callers(f"magpie-security:{skill}") == {f"security-{skill}"}
    t = write(
        tmp_path / "s.jsonl",
        skill_call(f"magpie-security:{skill}"),
        tool_result(),
        skill_call("magpie-security:issue-sync"),
        tool_result(),
    )
    assert check(t, "security-issue-sync") is None
    assert check(t, f"security-{skill}") is None


@pytest.mark.parametrize(
    ("outer", "doc_name", "inner"),
    [
        ("cve-allocate", "batch.md", "issue-sync"),
        ("issue-sync", "bulk-mode.md", "cve-allocate"),
        ("issue-sync", "bulk-mode.md", "issue-import"),
        ("issue-sync", "bulk-mode.md", "issue-triage"),
        ("issue-triage", "fast-track.md", "issue-invalidate"),
        ("issue-triage", "fast-track.md", "issue-deduplicate"),
    ],
)
def test_the_shipped_chained_hand_offs_are_skill_calls(tmp_path, outer, doc_name, inner):
    root = agent_guard.framework_root()
    if root is None:
        pytest.skip("not running from a framework tree")
    doc = (Path(root) / "plugins" / "magpie-security" / "skills" / outer / doc_name).read_text(
        encoding="utf-8"
    )
    assert f"magpie-security:{inner}" in doc
    assert "`Skill` tool" in doc
    assert agent_guard._skill_callers(f"magpie-security:{outer}") == {f"security-{outer}"}
    t = write(
        tmp_path / "s.jsonl",
        skill_call(f"magpie-security:{outer}"),
        tool_result(),
        skill_call(f"magpie-security:{inner}"),
        tool_result(),
    )
    assert check(t, f"security-{inner}") is None
    assert check(t, f"security-{outer}") is None


def test_a_caller_less_skill_does_not_switch_the_check_off(skills, tmp_path):
    # A known skill that names no caller adds nothing to the allowed set; it no
    # longer turns the rule off for the skills running around it.
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), skill_call("no-vetted-ops"))
    assert check(t, "security-issue-sync")
    assert check(t, "security-cve-allocate") is None


def test_only_caller_less_skills_running_allows(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("no-vetted-ops"))
    assert check(t, "security-issue-sync") is None


def test_a_slash_command_for_a_caller_less_skill_ends_the_previous_run(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), slash("magpie-security:no-vetted-ops"))
    assert check(t, "security-issue-sync") is None


def test_an_unknown_namespaced_slash_command_ends_the_previous_run(skills, tmp_path):
    # Another plugin's skill starts a run this guard cannot map, so it allows.
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), slash("custom:workflow"))
    assert check(t, "custom-workflow") is None


def test_a_built_in_slash_command_does_not_end_the_run(skills, tmp_path):
    t = write(tmp_path / "s.jsonl", skill_call("cve-allocate"), slash("compact"))
    assert check(t, "security-issue-sync")
    assert check(t, "security-cve-allocate") is None


def test_an_unknown_skill_has_no_callers_and_a_known_one_may_have_none(skills):
    assert agent_guard._skill_callers("someone-elses:skill") is None
    assert agent_guard._skill_callers("magpie-security:no-vetted-ops") == frozenset()


def test_a_skill_file_that_is_not_utf8_is_skipped(monkeypatch, tmp_path):
    d = tmp_path / "plugins" / "magpie-security" / "skills" / "odd"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_bytes(b"---\nname: \xff\xfe\n---\n")
    (d / "steps.md").write_bytes(b"\xff vetted-op --caller security-odd")
    (d / "more.md").write_text("Run `vetted-op --caller security-odd-two x`.\n")
    monkeypatch.setattr(agent_guard, "_skill_dirs", lambda: [("magpie-security", d)])
    agent_guard._skill_callers.cache_clear()
    try:
        assert agent_guard._skill_callers("magpie-security:odd") == {"security-odd-two"}
    finally:
        agent_guard._skill_callers.cache_clear()
