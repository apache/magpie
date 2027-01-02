#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#   https://www.apache.org/licenses/LICENSE-2.0

set -euo pipefail

# Run from a git hook (prek's spec-loop-runner-fixtures during a commit), git exports
# GIT_DIR / GIT_INDEX_FILE / GIT_WORK_TREE; a `git init` in a scratch repo
# would then re-initialise the real repository instead. Drop them.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR GIT_PREFIX

# The fake agents read stdin to the end: an inherited open one never ends.
exec </dev/null

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
# shellcheck source=tools/spec-loop/lib.sh
. "$ROOT/tools/spec-loop/lib.sh"

TMPDIR_TEST="$(mktemp -d "${TMPDIR:-/tmp}/spec-loop-fixtures.XXXXXX")"
trap 'rm -rf "$TMPDIR_TEST"' EXIT

fail() {
    printf 'FAIL: %s\n' "$*" >&2
    exit 1
}

assert_contains() {
    local file=$1 expected=$2
    grep -Fq -- "$expected" "$file" || fail "expected '$file' to contain: $expected"
}

assert_not_contains() {
    local file=$1 unexpected=$2
    ! grep -Fq -- "$unexpected" "$file" || fail "expected '$file' not to contain: $unexpected"
}

write_fixture() {
    local file=$1 text=$2
    printf '%s\n' "$text" > "$file"
}

test_prompt_assembly_build() {
    write_fixture "$TMPDIR_TEST/prompt.md" "PROMPT BODY"
    write_fixture "$TMPDIR_TEST/compact.md" "COMPACT INVENTORY"
    write_fixture "$TMPDIR_TEST/prs.md" "OPEN PR CONTEXT"
    write_fixture "$TMPDIR_TEST/branches.md" "LOCAL BRANCH CONTEXT"
    write_fixture "$TMPDIR_TEST/update.md" "UPDATE SCOPE"

    spec_loop_assemble_prompt_file \
        "$TMPDIR_TEST/prompt.md" "$TMPDIR_TEST/build.out" build true main control-branch \
        "$TMPDIR_TEST/compact.md" "$TMPDIR_TEST/prs.md" "$TMPDIR_TEST/branches.md" "$TMPDIR_TEST/update.md"

    assert_contains "$TMPDIR_TEST/build.out" "PROMPT BODY"
    assert_contains "$TMPDIR_TEST/build.out" "COMPACT INVENTORY"
    assert_contains "$TMPDIR_TEST/build.out" "OPEN PR CONTEXT"
    assert_contains "$TMPDIR_TEST/build.out" "LOCAL BRANCH CONTEXT"
    assert_contains "$TMPDIR_TEST/build.out" "git show control-branch:tools/spec-loop/IMPLEMENTATION_PLAN.md"
    assert_contains "$TMPDIR_TEST/build.out" "Implement the product change on the work branch"
    assert_not_contains "$TMPDIR_TEST/build.out" "UPDATE SCOPE"
}

test_prompt_assembly_update() {
    write_fixture "$TMPDIR_TEST/prompt.md" "PROMPT BODY"
    write_fixture "$TMPDIR_TEST/compact.md" "COMPACT INVENTORY"
    write_fixture "$TMPDIR_TEST/prs.md" "OPEN PR CONTEXT"
    write_fixture "$TMPDIR_TEST/branches.md" "LOCAL BRANCH CONTEXT"
    write_fixture "$TMPDIR_TEST/update.md" "UPDATE SCOPE"

    spec_loop_assemble_prompt_file \
        "$TMPDIR_TEST/prompt.md" "$TMPDIR_TEST/update.out" update true main control-branch \
        "$TMPDIR_TEST/compact.md" "$TMPDIR_TEST/prs.md" "$TMPDIR_TEST/branches.md" "$TMPDIR_TEST/update.md"

    assert_contains "$TMPDIR_TEST/update.out" "PROMPT BODY"
    assert_contains "$TMPDIR_TEST/update.out" "COMPACT INVENTORY"
    assert_contains "$TMPDIR_TEST/update.out" "LOCAL BRANCH CONTEXT"
    assert_contains "$TMPDIR_TEST/update.out" "Read the current specs from"
    assert_contains "$TMPDIR_TEST/update.out" "UPDATE SCOPE"
    assert_not_contains "$TMPDIR_TEST/update.out" "OPEN PR CONTEXT"
}

# Every fake agent is a link to one script, which finds its log by the name it
# was started as: macOS takes about 0.25 s to start a new executable file the
# first time, and one file pays that once.
make_fake_agent() {
    local path=$1 log=$2 script="$TMPDIR_TEST/fake-agent"
    if [ ! -e "$script" ]; then
        cat > "$script" <<'EOF'
#!/usr/bin/env bash
IFS= read -r log < "$0.log-path"
{
  printf 'argv:'
  printf ' <%s>' "$@"
  printf '\nstdin:'
  cat
  printf '\n'
} > "$log"
EOF
        chmod +x "$script"
    fi
    printf '%s\n' "$log" > "$path.log-path"
    ln -s "$script" "$path"
}

test_harness_command_construction() {
    write_fixture "$TMPDIR_TEST/prompt.md" "PROMPT BODY"
    make_fake_agent "$TMPDIR_TEST/claude" "$TMPDIR_TEST/claude.log"
    make_fake_agent "$TMPDIR_TEST/codex" "$TMPDIR_TEST/codex.log"

    # Unset effort: argv must not gain effort-related flags.
    spec_loop_launch_agent claude "$TMPDIR_TEST/claude" /repo "$TMPDIR_TEST/prompt.md" sonnet stream-json
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/claude.log" "<-p>"
    assert_not_contains "$TMPDIR_TEST/claude.log" "<--dangerously-skip-permissions>"
    assert_contains "$TMPDIR_TEST/claude.log" "<--permission-mode>"
    assert_contains "$TMPDIR_TEST/claude.log" "<acceptEdits>"
    assert_contains "$TMPDIR_TEST/claude.log" "<--allowedTools>"
    assert_contains "$TMPDIR_TEST/claude.log" "<Bash(git commit:*)>"
    assert_not_contains "$TMPDIR_TEST/claude.log" "<Bash(uv run:*)>"
    assert_contains "$TMPDIR_TEST/claude.log" "<Bash(uv run --project tools/spec-validator --group dev spec-validate:*)>"
    assert_contains "$TMPDIR_TEST/claude.log" "<--disallowedTools>"
    assert_contains "$TMPDIR_TEST/claude.log" "<Bash(git push:*)>"
    assert_contains "$TMPDIR_TEST/claude.log" "<Bash(gh:*)>"
    assert_contains "$TMPDIR_TEST/claude.log" "<--output-format=stream-json>"
    assert_contains "$TMPDIR_TEST/claude.log" "<--verbose>"
    assert_contains "$TMPDIR_TEST/claude.log" "<--model>"
    assert_contains "$TMPDIR_TEST/claude.log" "<sonnet>"
    assert_contains "$TMPDIR_TEST/claude.log" "stdin:PROMPT BODY"
    assert_not_contains "$TMPDIR_TEST/claude.log" "<--effort>"

    spec_loop_launch_agent codex "$TMPDIR_TEST/codex" /repo "$TMPDIR_TEST/prompt.md" gpt-5 stream-json
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/codex.log" "<exec>"
    assert_contains "$TMPDIR_TEST/codex.log" "<--dangerously-bypass-approvals-and-sandbox>"
    assert_contains "$TMPDIR_TEST/codex.log" "<--cd>"
    assert_contains "$TMPDIR_TEST/codex.log" "</repo>"
    assert_contains "$TMPDIR_TEST/codex.log" "<--model>"
    assert_contains "$TMPDIR_TEST/codex.log" "<gpt-5>"
    assert_contains "$TMPDIR_TEST/codex.log" "<--json>"
    assert_contains "$TMPDIR_TEST/codex.log" "<->"
    assert_contains "$TMPDIR_TEST/codex.log" "stdin:PROMPT BODY"
    assert_not_contains "$TMPDIR_TEST/codex.log" "<model_reasoning_effort="

    make_fake_agent "$TMPDIR_TEST/kiro-cli" "$TMPDIR_TEST/kiro.log"
    spec_loop_launch_agent kiro "$TMPDIR_TEST/kiro-cli" /repo "$TMPDIR_TEST/prompt.md" "" text
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/kiro.log" "<chat>"
    assert_contains "$TMPDIR_TEST/kiro.log" "<--v3>"
    assert_contains "$TMPDIR_TEST/kiro.log" "<--no-interactive>"
    assert_contains "$TMPDIR_TEST/kiro.log" "<--trust-all-tools>"
    assert_contains "$TMPDIR_TEST/kiro.log" "<PROMPT BODY>"
    assert_not_contains "$TMPDIR_TEST/kiro.log" "<--model>"
    assert_not_contains "$TMPDIR_TEST/kiro.log" "<--effort>"

    # Set-and-mapped: framework high → each CLI's top effort value.
    make_fake_agent "$TMPDIR_TEST/claude-effort" "$TMPDIR_TEST/claude-effort.log"
    spec_loop_launch_agent claude "$TMPDIR_TEST/claude-effort" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/claude-effort.log" "<--effort>"
    assert_contains "$TMPDIR_TEST/claude-effort.log" "<max>"

    make_fake_agent "$TMPDIR_TEST/codex-effort" "$TMPDIR_TEST/codex-effort.log"
    spec_loop_launch_agent codex "$TMPDIR_TEST/codex-effort" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/codex-effort.log" "<-c>"
    assert_contains "$TMPDIR_TEST/codex-effort.log" "<model_reasoning_effort=xhigh>"

    make_fake_agent "$TMPDIR_TEST/opencode" "$TMPDIR_TEST/opencode.log"
    spec_loop_launch_agent opencode "$TMPDIR_TEST/opencode" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/opencode.log" "<run>"
    assert_contains "$TMPDIR_TEST/opencode.log" "<--auto>"
    assert_contains "$TMPDIR_TEST/opencode.log" "<--variant>"
    assert_contains "$TMPDIR_TEST/opencode.log" "<max>"

    # OpenCode low is the one non-identity low mapping (low → minimal).
    make_fake_agent "$TMPDIR_TEST/opencode-low" "$TMPDIR_TEST/opencode-low.log"
    spec_loop_launch_agent opencode "$TMPDIR_TEST/opencode-low" /repo "$TMPDIR_TEST/prompt.md" "" text low
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/opencode-low.log" "<--variant>"
    assert_contains "$TMPDIR_TEST/opencode-low.log" "<minimal>"
    assert_not_contains "$TMPDIR_TEST/opencode-low.log" "<low>"

    # One medium case (identity mapping still worth pinning).
    make_fake_agent "$TMPDIR_TEST/claude-medium" "$TMPDIR_TEST/claude-medium.log"
    spec_loop_launch_agent claude "$TMPDIR_TEST/claude-medium" /repo "$TMPDIR_TEST/prompt.md" "" text medium
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/claude-medium.log" "<--effort>"
    assert_contains "$TMPDIR_TEST/claude-medium.log" "<medium>"

    make_fake_agent "$TMPDIR_TEST/kiro-effort" "$TMPDIR_TEST/kiro-effort.log"
    spec_loop_launch_agent kiro "$TMPDIR_TEST/kiro-effort" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/kiro-effort.log" "<--effort>"
    assert_contains "$TMPDIR_TEST/kiro-effort.log" "<max>"
    assert_not_contains "$TMPDIR_TEST/kiro-effort.log" "<--model>"

    # Set-but-unsupported: Cursor has no effort knob — omit silently.
    make_fake_agent "$TMPDIR_TEST/cursor-agent" "$TMPDIR_TEST/cursor.log"
    spec_loop_launch_agent cursor "$TMPDIR_TEST/cursor-agent" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/cursor.log" "<--print>"
    assert_contains "$TMPDIR_TEST/cursor.log" "<--force>"
    assert_contains "$TMPDIR_TEST/cursor.log" "<--trust>"
    assert_not_contains "$TMPDIR_TEST/cursor.log" "<--effort>"
    assert_not_contains "$TMPDIR_TEST/cursor.log" "<--variant>"
    assert_not_contains "$TMPDIR_TEST/cursor.log" "model_reasoning_effort"

    # Antigravity CLI: headless -p, effort forwarded, never auto-approved.
    make_fake_agent "$TMPDIR_TEST/agy" "$TMPDIR_TEST/agy.log"
    spec_loop_launch_agent antigravity "$TMPDIR_TEST/agy" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/agy.log" "<-p> <PROMPT BODY>"
    assert_contains "$TMPDIR_TEST/agy.log" "<--output-format> <text>"
    assert_contains "$TMPDIR_TEST/agy.log" "<--effort> <max>"
    assert_not_contains "$TMPDIR_TEST/agy.log" "<--dangerously-skip-permissions>"
    assert_not_contains "$TMPDIR_TEST/agy.log" "<--mode>"
    assert_not_contains "$TMPDIR_TEST/agy.log" "<--model>"

    make_fake_agent "$TMPDIR_TEST/agy-model" "$TMPDIR_TEST/agy-model.log"
    spec_loop_launch_agent antigravity "$TMPDIR_TEST/agy-model" /repo "$TMPDIR_TEST/prompt.md" agy-test stream-json low
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/agy-model.log" "<--output-format> <stream-json>"
    assert_contains "$TMPDIR_TEST/agy-model.log" "<--model> <agy-test>"
    assert_contains "$TMPDIR_TEST/agy-model.log" "<--effort> <low>"

    # Pi: headless -p, text by default, --thinking for effort, no approval flag.
    make_fake_agent "$TMPDIR_TEST/pi" "$TMPDIR_TEST/pi.log"
    spec_loop_launch_agent pi "$TMPDIR_TEST/pi" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/pi.log" "<-p> <PROMPT BODY>"
    assert_contains "$TMPDIR_TEST/pi.log" "<--thinking> <max>"
    assert_not_contains "$TMPDIR_TEST/pi.log" "<--mode>"
    assert_not_contains "$TMPDIR_TEST/pi.log" "<--model>"
    assert_not_contains "$TMPDIR_TEST/pi.log" "<--magpie-no-sandbox>"
    assert_not_contains "$TMPDIR_TEST/pi.log" "<--no-extensions>"

    make_fake_agent "$TMPDIR_TEST/pi-model" "$TMPDIR_TEST/pi-model.log"
    spec_loop_launch_agent pi "$TMPDIR_TEST/pi-model" /repo "$TMPDIR_TEST/prompt.md" anthropic/claude-test stream-json low
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/pi-model.log" "<--mode> <json>"
    assert_contains "$TMPDIR_TEST/pi-model.log" "<--model> <anthropic/claude-test>"
    assert_contains "$TMPDIR_TEST/pi-model.log" "<--thinking> <low>"

    # Goose: `run --no-session -i <prompt file>`, no effort flag, no approval bypass.
    make_fake_agent "$TMPDIR_TEST/goose" "$TMPDIR_TEST/goose.log"
    spec_loop_launch_agent goose "$TMPDIR_TEST/goose" /repo "$TMPDIR_TEST/prompt.md" "" text high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/goose.log" "<run> <--no-session>"
    assert_contains "$TMPDIR_TEST/goose.log" "<-i> <$TMPDIR_TEST/prompt.md>"
    assert_not_contains "$TMPDIR_TEST/goose.log" "<--model>"
    assert_not_contains "$TMPDIR_TEST/goose.log" "<--thinking>"
    assert_not_contains "$TMPDIR_TEST/goose.log" "GOOSE_MODE"

    make_fake_agent "$TMPDIR_TEST/goose-model" "$TMPDIR_TEST/goose-model.log"
    spec_loop_launch_agent goose "$TMPDIR_TEST/goose-model" /repo "$TMPDIR_TEST/prompt.md" claude-test text low
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/goose-model.log" "<--model> <claude-test>"

    # Grok Build 1.0.50: prompt-file headless mode, explicit cwd,
    # unattended approval, remote-write denies, output mapping, model,
    # and framework effort mapping.
    make_fake_agent "$TMPDIR_TEST/grok" "$TMPDIR_TEST/grok.log"
    spec_loop_launch_agent grok "$TMPDIR_TEST/grok" /repo "$TMPDIR_TEST/prompt.md" grok-test stream-json high
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/grok.log" "<--always-approve>"
    assert_contains "$TMPDIR_TEST/grok.log" "<--cwd> </repo>"
    assert_contains "$TMPDIR_TEST/grok.log" "<--deny> <Bash(git push:*)>"
    assert_contains "$TMPDIR_TEST/grok.log" "<--deny> <Bash(gh:*)>"
    assert_contains "$TMPDIR_TEST/grok.log" "<--output-format> <streaming-json>"
    assert_contains "$TMPDIR_TEST/grok.log" "<--model> <grok-test>"
    assert_contains "$TMPDIR_TEST/grok.log" "<--reasoning-effort> <high>"
    assert_contains "$TMPDIR_TEST/grok.log" "<--prompt-file> <$TMPDIR_TEST/prompt.md>"
    assert_not_contains "$TMPDIR_TEST/grok.log" "stdin:PROMPT BODY"

    # Default text output maps to Grok's plain headless format and unset
    # effort must not add a reasoning-effort flag.
    spec_loop_launch_agent grok "$TMPDIR_TEST/grok" /repo "$TMPDIR_TEST/prompt.md" "" text
    wait "$SPEC_LOOP_AGENT_PID"
    assert_contains "$TMPDIR_TEST/grok.log" "<--output-format> <plain>"
    assert_not_contains "$TMPDIR_TEST/grok.log" "<--reasoning-effort>"
    assert_not_contains "$TMPDIR_TEST/grok.log" "<--model>"

    # Freehand: headless `-p -` reading stdin, `--json` for stream-json, `--effort`.
    make_fake_agent "$TMPDIR_TEST/freehand" "$TMPDIR_TEST/freehand.log"
    spec_loop_launch_agent freehand "$TMPDIR_TEST/freehand" /repo "$TMPDIR_TEST/prompt.md" freehand-test stream-json high
    wait
    assert_contains "$TMPDIR_TEST/freehand.log" "<--model> <freehand-test>"
    assert_contains "$TMPDIR_TEST/freehand.log" "<--json>"
    assert_contains "$TMPDIR_TEST/freehand.log" "<--effort> <max>"
    assert_contains "$TMPDIR_TEST/freehand.log" "<-p> <PROMPT BODY>"
}

# loop.sh validates SPEC_LOOP_EFFORT at startup (reject anything other than
# low|medium|high|empty). That gate is not exercised here — these fixtures
# only call lib.sh helpers — so keep a manual check in the PR test plan.

test_claude_allowed_tools_are_exact_prefixes() {
    # The root sits under a dot directory, like a .claude/worktrees checkout.
    local root="$TMPDIR_TEST/.worktrees/allow-root" out
    mkdir -p "$root/tools/alpha" "$root/tools/nested/beta" "$root/tools/bad name" \
             "$root/tools/alpha/tests/fixture" "$root/tools/.venv/x"
    touch "$root/tools/alpha/pyproject.toml" "$root/tools/nested/beta/pyproject.toml" \
          "$root/tools/bad name/pyproject.toml" "$root/tools/alpha/tests/fixture/pyproject.toml" \
          "$root/tools/.venv/x/pyproject.toml"
    out="$(spec_loop_claude_allowed_tools "$root")"
    printf '%s\n' "$out" > "$TMPDIR_TEST/allowed.txt"
    assert_contains "$TMPDIR_TEST/allowed.txt" "Bash(uv run --project tools/alpha --group dev pytest:*)"
    assert_contains "$TMPDIR_TEST/allowed.txt" "Bash(uv run --project tools/nested/beta python -m pytest:*)"
    assert_contains "$TMPDIR_TEST/allowed.txt" "Bash(uv run --project tools/skill-evals skill-eval:*)"
    assert_not_contains "$TMPDIR_TEST/allowed.txt" "bad name"
    assert_not_contains "$TMPDIR_TEST/allowed.txt" "tools/alpha/tests"
    assert_not_contains "$TMPDIR_TEST/allowed.txt" ".venv"
    assert_not_contains "$TMPDIR_TEST/allowed.txt" "Bash(uv run:*)"
    # `bash -n +n -c …` executes, so no bash entry may be pre-approved.
    assert_not_contains "$TMPDIR_TEST/allowed.txt" "Bash(bash"
    assert_contains "$TMPDIR_TEST/allowed.txt" "Bash(shellcheck:*)"
    # No uv entry may carry a wildcard before its trailing `:*`.
    if printf '%s\n' "$out" | grep '^Bash(uv ' | sed 's/:\*)$//' | grep -q '\*'; then
        fail "a uv allow entry has an inner wildcard"
    fi
}

test_last_sync_marker_helpers() {
    local marker="$TMPDIR_TEST/.last-sync"
    spec_loop_write_last_sync_marker "$marker" "abcdef1234567890"
    assert_contains "$marker" "abcdef1234567890"

    local branch
    branch="$(spec_loop_marker_branch_name "abcdef1234567890")"
    [ "$branch" = "advance-last-sync-abcdef1" ] || fail "unexpected marker branch: $branch"
}

# The plan and update beats must not queue or keep a Known gap on a name
# match (spec-gap-staleness.md acceptance 1 and 2). Pin the rule's three
# evidence kinds in both prompts so a rewrite cannot drop it unnoticed.
test_prompts_carry_the_evidence_rule() {
    local prompt kind
    for prompt in "$ROOT/tools/spec-loop/PROMPT_plan.md" "$ROOT/tools/spec-loop/PROMPT_update.md"; do
        for kind in "call site" "file content" "counted value"; do
            grep -Fiq -- "$kind" "$prompt" || fail "expected '$prompt' to name the evidence kind: $kind"
        done
        assert_contains "$prompt" "gap-closes-when"
    done
    assert_contains "$ROOT/tools/spec-loop/PROMPT_plan.md" "*Verified open:*"
    assert_contains "$ROOT/tools/spec-loop/PROMPT_plan.md" "The presence of a name is **not** evidence"
    assert_contains "$ROOT/tools/spec-loop/PROMPT_update.md" "A name match is not evidence"
}

# The update beat's incremental diff must see a skill edit. Skill content lives
# under plugins/magpie-<family>/skills/; skills/<name> is a symlink into it, so an
# edit there changes nothing under .claude/skills and the old pathspec missed it.
test_update_pathspec_sees_skill_and_doc_edits() {
    command -v git >/dev/null 2>&1 || { echo "skip: git not on PATH"; return 0; }
    local repo="$TMPDIR_TEST/pathspec-repo"
    mkdir -p "$repo/plugins/magpie-issue/skills/triage" "$repo/docs/setup" "$repo/skills"
    printf 'v1\n' > "$repo/plugins/magpie-issue/skills/triage/SKILL.md"
    printf 'v1\n' > "$repo/docs/setup/guide.md"
    ln -s ../plugins/magpie-issue/skills/triage "$repo/skills/issue-triage"
    git -C "$repo" init -q -b main
    git -C "$repo" -c user.name=t -c user.email=t@example.invalid add -A
    git -C "$repo" -c user.name=t -c user.email=t@example.invalid -c commit.gpgsign=false commit -q -m one
    local prev; prev="$(git -C "$repo" rev-parse HEAD)"
    printf 'v2\n' > "$repo/plugins/magpie-issue/skills/triage/SKILL.md"
    printf 'v2\n' > "$repo/docs/setup/guide.md"
    git -C "$repo" -c user.name=t -c user.email=t@example.invalid -c commit.gpgsign=false commit -qam two

    local pathspec=()
    while IFS= read -r p; do pathspec+=("$p"); done < <(spec_loop_update_pathspec)
    local changed
    changed="$(git -C "$repo" diff --name-only "$prev..HEAD" -- "${pathspec[@]}")"
    printf '%s\n' "$changed" > "$TMPDIR_TEST/pathspec.out"
    assert_contains "$TMPDIR_TEST/pathspec.out" "plugins/magpie-issue/skills/triage/SKILL.md"
    assert_contains "$TMPDIR_TEST/pathspec.out" "docs/setup/guide.md"

    # The old pathspec is the regression: it saw neither edit.
    local old
    old="$(git -C "$repo" diff --name-only "$prev..HEAD" -- .claude/skills tools docs/modes.md)"
    [ -z "$old" ] || fail "fixture is wrong: the old pathspec should have missed both edits, got: $old"

    # loop.sh must use the shared pathspec, not a literal list of its own.
    ! grep -Fq -- '-- .claude/skills tools docs/modes.md' "$ROOT/tools/spec-loop/loop.sh" \
        || fail "loop.sh still carries the old literal pathspec"
    grep -Fq 'SPEC_LOOP_UPDATE_PATHSPEC' "$ROOT/tools/spec-loop/loop.sh" \
        || fail "loop.sh does not use SPEC_LOOP_UPDATE_PATHSPEC"
}

# Every skill family's files must reach the update beat's diff, and from there a
# family spec: the pathspec has to cover each plugins/magpie-<family>/ with
# skills, its docs/<family>/ pages, the eval suites and the specs themselves.
# spec-scope then maps a family change to the family spec (dry run below).
test_update_pathspec_covers_every_family() {
    local pathspec=() p covered entry family docs
    while IFS= read -r p; do pathspec+=("$p"); done < <(spec_loop_update_pathspec)
    covered() {
        local path=$1 e
        for e in "${pathspec[@]}"; do
            case "$path" in "$e" | "$e"/*) return 0 ;; esac
        done
        return 1
    }
    for entry in "$ROOT"/plugins/magpie-*/skills; do
        [ -d "$entry" ] || continue
        family=${entry%/skills}
        family=${family##*/magpie-}
        covered "plugins/magpie-$family/skills/x/SKILL.md" || fail "pathspec misses plugins/magpie-$family/"
        docs="docs/$family"
        [ "$family" = issue ] && docs="docs/issue-management"
        covered "$docs/README.md" || fail "pathspec misses $docs/"
    done
    covered "tools/skill-evals/evals/x/README.md" || fail "pathspec misses the eval suites"
    covered ".agents/skills/magpie-issue-triage" || fail "pathspec misses canonical skill links"
    covered "tools/spec-loop/specs/x.md" || fail "pathspec misses the specs"

    # Dry run of the update selection: changed family paths go through the same
    # spec-scope mapping loop.sh uses, and each must select its family spec.
    # An unpacked source archive has no .git to find the root by, so the root is
    # passed, and the call runs from a directory outside any repository to keep it so.
    command -v uv >/dev/null 2>&1 || { echo "skip: uv not on PATH"; return 0; }
    local selected
    selected="$(cd "$TMPDIR_TEST" && printf '%s\n' \
        plugins/magpie-release-management/skills/rc-cut/SKILL.md \
        docs/mentoring/README.md \
        tools/skill-evals/evals/list-skills/README.md \
        | uv run --quiet --project "$ROOT/tools/spec-inventory" spec-scope --repo-root "$ROOT")" \
        || fail "spec-scope failed"
    printf '%s\n' "$selected" > "$TMPDIR_TEST/scope.out"
    assert_contains "$TMPDIR_TEST/scope.out" "tools/spec-loop/specs/release-management-lifecycle.md"
    assert_contains "$TMPDIR_TEST/scope.out" "tools/spec-loop/specs/release-management-skills.md"
    assert_contains "$TMPDIR_TEST/scope.out" "tools/spec-loop/specs/mentoring-mode.md"
    assert_contains "$TMPDIR_TEST/scope.out" "tools/spec-loop/specs/utilities-family.md"
}

test_single_flight_lock_helpers() {
    local lock="$TMPDIR_TEST/lock" host
    host="$(spec_loop_lock_host)"
    # A finished child's pid: gone on this host.
    local dead_pid
    ( : ) & dead_pid=$!; wait "$dead_pid"

    # First acquire wins and records this process as owner, atomically with
    # the lock itself (the owner is the link target).
    spec_loop_lock_acquire "$lock" || fail "first acquire should succeed"
    [ -L "$lock" ] || fail "the lock should be a symbolic link"
    case "$(spec_loop_lock_read "$lock")" in "$$ $host "*) ;; *) fail "owner should name this pid: $(spec_loop_lock_read "$lock")" ;; esac

    # Second acquire against the live owner is refused with exit 1 and the
    # already_running line, and the lock is left in place.
    local out rc
    rc=0; out="$(spec_loop_lock_acquire "$lock")" || rc=$?
    [ "$rc" = 1 ] || fail "second acquire should return 1, got $rc"
    case "$out" in already_running:*) ;; *) fail "expected already_running line, got: $out" ;; esac
    case "$out" in *"pid $$ "*) ;; *) fail "already_running line should name the holder pid: $out" ;; esac
    [ -L "$lock" ] || fail "contended acquire must not remove the live lock"

    # Release removes it; a fresh acquire then succeeds.
    spec_loop_lock_release "$lock"
    [ ! -L "$lock" ] || fail "release should remove the lock"
    spec_loop_lock_acquire "$lock" || fail "acquire after release should succeed"
    spec_loop_lock_release "$lock"

    # Release by a non-owner is a no-op.
    ln -s "999999 $host now" "$lock"
    spec_loop_lock_release "$lock"
    [ -L "$lock" ] || fail "release must not remove a lock owned by another pid"
    rm -f "$lock"

    # Stale lock: owner pid on this host is gone. Taken over, exit 0.
    ln -s "$dead_pid $host 2026-01-01T00:00:00Z" "$lock"
    spec_loop_lock_acquire "$lock" 2>"$TMPDIR_TEST/stale.err" || fail "stale lock should be taken over"
    assert_contains "$TMPDIR_TEST/stale.err" "removed stale lock"
    case "$(spec_loop_lock_read "$lock")" in "$$ "*) ;; *) fail "the taker should own the lock" ;; esac
    spec_loop_lock_release "$lock"

    # Two starters race over one stale lock: A takes it over and holds a
    # fresh lock before B, which read the same dead owner, tries its own
    # takeover. B must not touch A's live lock.
    local seen="$dead_pid $host 2026-01-01T00:00:00Z"
    ln -s "$seen" "$lock"
    spec_loop_lock_takeover "$lock" "$seen" || fail "the first takeover should win"
    ln -s "$$ $host 2026-01-02T00:00:00Z" "$lock"
    if spec_loop_lock_takeover "$lock" "$seen"; then
        fail "a second takeover from the same stale read must lose"
    fi
    case "$(spec_loop_lock_read "$lock")" in "$$ "*) ;; *) fail "the losing takeover must leave the live lock alone" ;; esac
    [ ! -L "$lock.takeover" ] || fail "no takeover link may be left behind"
    rm -f "$lock"

    # A takeover in progress (its link present) makes another starter back
    # off; one left behind by a crashed starter is cleared after a minute.
    ln -s "$seen" "$lock"
    ln -s "424242" "$lock.takeover"
    if spec_loop_lock_takeover "$lock" "$seen"; then
        fail "a takeover must not run while another one holds the takeover link"
    fi
    [ -L "$lock" ] || fail "a blocked takeover must leave the lock alone"
    touch -h -t 202601010000 "$lock.takeover"
    spec_loop_lock_takeover "$lock" "$seen" || true
    [ ! -L "$lock.takeover" ] || fail "an old takeover link should be cleared"
    spec_loop_lock_takeover "$lock" "$seen" || fail "the takeover should succeed once the old link is gone"
    rm -f "$lock"

    # Another host: respected while its heartbeat is fresh, taken over once
    # it is older than SPEC_LOOP_LOCK_STALE_MIN (a crashed container, whose
    # hostname never comes back, no longer blocks every later run).
    ln -s "$dead_pid some-other-host 2026-01-01T00:00:00Z" "$lock"
    rc=0; out="$(spec_loop_lock_acquire "$lock")" || rc=$?
    [ "$rc" = 1 ] || fail "a fresh foreign-host lock should be respected, got rc=$rc"
    case "$out" in *some-other-host*) ;; *) fail "expected the foreign host in: $out" ;; esac
    touch -h -t 202601010000 "$lock"
    spec_loop_lock_acquire "$lock" 2>"$TMPDIR_TEST/foreign.err" || fail "a foreign-host lock with an old heartbeat should be taken over"
    assert_contains "$TMPDIR_TEST/foreign.err" "no heartbeat for over"
    spec_loop_lock_release "$lock"

    # A live pid on this host with an old heartbeat (for example a pid reused
    # by an unrelated process) is stale too.
    ln -s "$$ $host 2026-01-01T00:00:00Z" "$lock"
    touch -h -t 202601010000 "$lock"
    [ -n "$(spec_loop_lock_stale_reason "$lock" "$$" "$host")" ] || fail "an old heartbeat should make a live pid's lock stale"
    rm -f "$lock"

    # A pid that exists but belongs to another user (kill -0 fails with
    # EPERM) is alive. pid 1 is root's; skip when the tests run as root.
    if [ "$(id -u)" != 0 ]; then
        spec_loop_pid_alive 1 || fail "an EPERM pid must count as alive"
    fi
    spec_loop_pid_alive "$dead_pid" && fail "a gone pid must not count as alive"

    # Something that is not a spec-loop lock is never removed.
    mkdir "$lock"
    rc=0; spec_loop_lock_acquire "$lock" 2>/dev/null || rc=$?
    [ "$rc" = 2 ] || fail "a directory at the lock path should be an error, got rc=$rc"
    [ -d "$lock" ] || fail "a foreign directory at the lock path must be left alone"
    rmdir "$lock"

    # Handoff: the lock now names the agent, so the runner's release is a
    # no-op and the agent's pid decides staleness.
    spec_loop_lock_acquire "$lock" || fail "acquire before handoff"
    sleep 30 & local agent=$!
    spec_loop_lock_handoff "$lock" "$agent" || fail "handoff should succeed"
    case "$(spec_loop_lock_read "$lock")" in "$agent $host "*) ;; *) fail "the lock should name the agent after handoff" ;; esac
    spec_loop_lock_release "$lock"
    [ -L "$lock" ] || fail "the runner must not release a lock it handed off"
    rc=0; spec_loop_lock_acquire "$lock" >/dev/null || rc=$?
    [ "$rc" = 1 ] || fail "a lock held for a live agent should be respected, got rc=$rc"
    kill "$agent" 2>/dev/null; wait "$agent" 2>/dev/null || true
    spec_loop_lock_acquire "$lock" 2>/dev/null || fail "the lock should be taken over once the agent is gone"
    spec_loop_lock_release "$lock"
}

test_lock_heartbeat() {
    local lock="$TMPDIR_TEST/hb-lock" host
    host="$(spec_loop_lock_host)"
    sleep 30 & local holder=$!
    ln -s "$holder $host 2026-01-01T00:00:00Z" "$lock"
    touch -h -t 202601010000 "$lock"
    SPEC_LOOP_LOCK_BEAT_SEC=0.2 spec_loop_lock_heartbeat "$lock" & local beat=$!
    sleep 1
    [ -z "$(find "$lock" -maxdepth 0 -mmin +1)" ] || fail "the heartbeat should refresh the lock's mtime"
    kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null || true
    local i
    for ((i = 0; i < 20; i++)); do
        kill -0 "$beat" 2>/dev/null || break
        sleep 0.2
    done
    if kill -0 "$beat" 2>/dev/null; then
        kill "$beat"
        fail "the heartbeat should stop once the pid it beats for is gone"
    fi
    wait "$beat" 2>/dev/null || true
    rm -f "$lock"
}

test_stop_agent_helper() {
    # An agent that exits on TERM is stopped; one that ignores TERM is
    # reported as still running, so the runner keeps its lock.
    sleep 30 & local polite=$!
    spec_loop_stop_agent "$polite" 5 || fail "an agent that exits on TERM should be stopped"
    spec_loop_pid_running "$polite" && fail "the stopped agent must be gone"
    wait "$polite" 2>/dev/null || true
    bash -c 'trap "" TERM; sleep 30' & local stubborn=$!
    sleep 0.2
    if spec_loop_stop_agent "$stubborn" 1; then
        fail "an agent that ignores TERM must be reported as still running"
    fi
    # When ps is missing or denied, a live process still counts as running.
    ( ps() { :; }; spec_loop_pid_running "$stubborn" ) || fail "empty ps output must not read as gone"
    kill -KILL "$stubborn" 2>/dev/null
    wait "$stubborn" 2>/dev/null || true
    spec_loop_stop_agent "" 1 || fail "no agent means nothing to stop"
}

# End to end: a second loop.sh against a held lock exits 0 with the
# already_running line and never launches the agent; SPEC_LOOP_LOCK=off
# skips the lock. Needs a throwaway git repository because loop.sh refuses
# to run outside one.
test_loop_single_flight_end_to_end() {
    command -v git >/dev/null 2>&1 || { echo "skip: git not on PATH"; return 0; }
    local repo
    repo="$(cd "$TMPDIR_TEST" && pwd -P)/repo"
    mkdir -p "$repo/tools/spec-loop" "$TMPDIR_TEST/bin"
    cp "$ROOT/tools/spec-loop/loop.sh" "$ROOT/tools/spec-loop/lib.sh" "$repo/tools/spec-loop/"
    cp "$ROOT"/tools/spec-loop/PROMPT_*.md "$repo/tools/spec-loop/"
    : > "$repo/tools/spec-loop/IMPLEMENTATION_PLAN.md"
    git -C "$repo" init -q -b main
    git -C "$repo" -c user.name=t -c user.email=t@example.invalid add -A
    git -C "$repo" -c user.name=t -c user.email=t@example.invalid -c commit.gpgsign=false commit -q -m init

    # A fake agent that records whether it was ever launched.
    local agent_log="$TMPDIR_TEST/agent-launched"
    printf '#!/usr/bin/env bash\necho launched >> "%s"\n' "$agent_log" > "$TMPDIR_TEST/bin/claude"
    chmod +x "$TMPDIR_TEST/bin/claude"

    # Hold the lock as a live process (this shell), then start a loop.
    local lock="$repo/tools/spec-loop/.lock"
    ln -s "$$ $(spec_loop_lock_host) 2026-01-01T00:00:00Z" "$lock"

    local out rc
    rc=0; out="$(cd "$repo" && PATH="$TMPDIR_TEST/bin:$PATH" bash tools/spec-loop/loop.sh build 1 2>&1)" || rc=$?
    [ "$rc" = 0 ] || fail "loop.sh should exit 0 when already running, got $rc: $out"
    case "$out" in *already_running:*) ;; *) fail "expected already_running in loop output: $out" ;; esac
    [ ! -e "$agent_log" ] || fail "agent must not launch while another loop holds the lock"
    [ -L "$lock" ] || fail "the second loop must not remove the first loop's lock"

    # A bad argument exits 1 before touching the lock, so the holder keeps it.
    rc=0; out="$(cd "$repo" && PATH="$TMPDIR_TEST/bin:$PATH" bash tools/spec-loop/loop.sh bogus 2>&1)" || rc=$?
    [ "$rc" = 1 ] || fail "unknown argument should still exit 1, got $rc"
    [ -L "$lock" ] || fail "an early exit must not release someone else's lock"

    # SPEC_LOOP_LOCK=off: the held lock is ignored and the agent runs.
    rc=0; out="$(cd "$repo" && SPEC_LOOP_LOCK=off PATH="$TMPDIR_TEST/bin:$PATH" bash tools/spec-loop/loop.sh plan 1 2>&1)" || rc=$?
    [ "$rc" = 0 ] || fail "SPEC_LOOP_LOCK=off run should exit 0, got $rc: $out"
    case "$out" in *"Lock:   off"*) ;; *) fail "expected the lock-off banner line in: $out" ;; esac
    [ -e "$agent_log" ] || fail "agent should launch when the lock is off"
    [ -L "$lock" ] || fail "a lock-off run must leave the other loop's lock alone"
    rm -f "$lock"

    # Normal run: the loop takes the lock and releases it on exit.
    rc=0; out="$(cd "$repo" && PATH="$TMPDIR_TEST/bin:$PATH" bash tools/spec-loop/loop.sh plan 1 2>&1)" || rc=$?
    [ "$rc" = 0 ] || fail "plan run should exit 0, got $rc: $out"
    case "$out" in *"Lock:   $lock"*) ;; *) fail "expected the lock banner line in: $out" ;; esac
    [ ! -L "$lock" ] || fail "lock should be released when the loop exits"

    # TERM while an agent that ignores TERM is running: the loop exits 143
    # (not 0) and hands the lock to the agent, so a new start is refused
    # until the agent is gone.
    local agent_pidfile="$TMPDIR_TEST/agent-pid"
    printf '#!/usr/bin/env bash\ntrap "" TERM\necho $$ > "%s"\nsleep 30\n' "$agent_pidfile" > "$TMPDIR_TEST/bin/claude"
    chmod +x "$TMPDIR_TEST/bin/claude"
    (cd "$repo" && SPEC_LOOP_STOP_TIMEOUT=1 SPEC_LOOP_LOCK_BEAT_SEC=0.2 PATH="$TMPDIR_TEST/bin:$PATH" exec bash tools/spec-loop/loop.sh plan 1 >/dev/null 2>&1) & local loop=$!
    local i
    for ((i = 0; i < 100; i++)); do [ -s "$agent_pidfile" ] && break; sleep 0.1; done
    [ -s "$agent_pidfile" ] || fail "the stubborn agent never started"
    local agent; agent="$(cat "$agent_pidfile")"
    kill -TERM "$loop"
    rc=0; wait "$loop" || rc=$?
    [ "$rc" = 143 ] || fail "a TERM-stopped loop should exit 143, got $rc"
    case "$(spec_loop_lock_read "$lock")" in "$agent "*) ;; *) fail "the lock should name the still-running agent: $(spec_loop_lock_read "$lock")" ;; esac
    rc=0; out="$(cd "$repo" && PATH="$TMPDIR_TEST/bin:$PATH" bash tools/spec-loop/loop.sh plan 1 2>&1)" || rc=$?
    case "$out" in *already_running:*) ;; *) fail "a start while the agent runs must be refused: $out" ;; esac
    kill -KILL "$agent" 2>/dev/null
    rm -f "$lock"
}

test_prompt_assembly_build
test_prompt_assembly_update
test_prompts_carry_the_evidence_rule
test_update_pathspec_sees_skill_and_doc_edits
test_update_pathspec_covers_every_family
test_harness_command_construction
test_claude_allowed_tools_are_exact_prefixes
test_last_sync_marker_helpers
test_single_flight_lock_helpers
test_lock_heartbeat
test_stop_agent_helper
test_loop_single_flight_end_to_end

printf 'spec-loop runner fixtures: OK\n'
