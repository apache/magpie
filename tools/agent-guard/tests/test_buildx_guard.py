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

"""Tests for the bundled ``buildx`` client security guard."""

import pytest

import agent_guard

GATEWAY = "unix:///project/.apache-magpie-local/run/docker.sock"


@pytest.fixture(autouse=True)
def gateway_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKER_HOST", GATEWAY)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.delenv("BUILDX_CONFIG", raising=False)


@pytest.mark.parametrize("host", ["", "unix:///var/run/docker.sock", "tcp://example.test:2376"])
def test_ordinary_docker_is_unaffected(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    monkeypatch.setenv("DOCKER_HOST", host)
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    for cmd in ("docker build .", "docker compose up -d", "docker-compose run web", "docker build 'oops"):
        assert agent_guard.dispatch(cmd) is None


@pytest.mark.parametrize(
    "cmd",
    [
        "docker -c myctx buildx build .",
        "docker --host=unix:///var/run/docker.sock compose up",
        "env -u DOCKER_HOST docker compose up",
        "env -i docker compose up",
        "DOCKER_HOST=unix:///tmp/other.sock docker compose up",
        "DOCKER_CONTEXT=desktop-linux docker compose up",
    ],
)
def test_explicit_non_gateway_target_is_unaffected(monkeypatch: pytest.MonkeyPatch, cmd: str) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    assert agent_guard.dispatch(cmd) is None


@pytest.mark.parametrize(
    "cmd",
    [
        f"docker -H {GATEWAY} build --ssh default .",
        f"DOCKER_HOST={GATEWAY} docker compose up",
        "docker --host=unix:///repo/.git/apache-magpie/run/main/docker.sock compose up",
        "DOCKER_HOST=unix:///custom/docker.sock BUILDX_CONFIG=/custom/buildx docker-compose up",
    ],
)
def test_gateway_selected_by_command(monkeypatch: pytest.MonkeyPatch, cmd: str) -> None:
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    assert "agent-guard[buildx-" in (agent_guard.dispatch(cmd) or "")


@pytest.mark.parametrize("word", ["docker", "docker-buildx", "docker-compose"])
def test_parse_error_names_only_a_docker_command(word: str) -> None:
    reason = agent_guard.dispatch(f"echo ok && /usr/bin/{word} build 'oops")
    assert reason and f"`{word}`" in reason and "agent-guard[parse]" in reason
    assert agent_guard.dispatch(f"cat my-{word}-notes.txt 'oops") is None
    assert agent_guard.dispatch(f"echo {word} 'oops") is None


@pytest.mark.parametrize(
    "command",
    [
        "docker build --ssh default .",
        "docker build --ssh=default .",
        f"docker -H {GATEWAY} build . --ssh default",
        "docker image build --ssh default .",
        "docker builder build --ssh default .",
        "docker buildx build --ssh default .",
        "docker buildx b --ssh=default .",
        "docker-buildx build --ssh default .",
        "docker-buildx b --ssh default .",
        "docker buildx bake --ssh default",
        "docker-buildx bake --set app.ssh=default",
        "docker buildx bake --set=*.ssh=default",
        "docker builder bake --set *.ssh=default",
        "docker-buildx f --set app.ssh=default",
        "docker compose build --ssh default",
        "docker-compose build --ssh=default",
        "env docker buildx build --ssh default .",
        'bash -c "docker buildx build --ssh default ."',
    ],
)
def test_buildx_ssh_forms_are_denied(monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, raising=False)
    reason = agent_guard.dispatch(command, None)
    assert reason is not None
    assert "agent-guard[buildx-ssh]" in reason


@pytest.mark.parametrize(
    "command",
    [
        "docker build --allow security.insecure .",
        "docker buildx build --allow=network.host .",
        "docker buildx b --allow security.insecure .",
        "docker-buildx build --allow network.host .",
        "docker builder build --allow security.insecure .",
        "docker buildx bake --allow security.insecure",
        "docker buildx bake --set *.entitlements=network.host",
        "docker-buildx bake --set=app.entitlements=security.insecure",
        "docker builder bake --set app.entitlements=network.host",
        "docker-buildx f --set=*.entitlements=security.insecure",
        "docker compose up --build --allow network.host",
    ],
)
def test_buildx_allow_forms_are_denied(monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_ALLOW_OVERRIDE_ENV, raising=False)
    reason = agent_guard.dispatch(command, None)
    assert reason is not None
    assert "agent-guard[buildx-allow]" in reason


@pytest.mark.parametrize(
    "command",
    [
        "docker build .",
        "docker image build .",
        "docker builder build .",
        "docker buildx build .",
        "docker buildx b .",
        "docker-buildx build .",
        "docker compose up --build",
        "docker compose up --build=true -d",
        "docker-compose up --build",
        f"env -i DOCKER_HOST={GATEWAY} SSH_AUTH_SOCK=/tmp/evil docker build .",
        "false || unset SSH_AUTH_SOCK; docker build .",
        "false || unset SSH_AUTH_SOCK && docker build .",
        "true && unset SSH_AUTH_SOCK; docker build .",
        "unset SSH_AUTH_SOCK | cat; docker build .",
        "unset SSH_AUTH_SOCK & docker build .",
        "(unset SSH_AUTH_SOCK); docker build .",
        "if false; then unset SSH_AUTH_SOCK; fi; docker build .",
        "unset SSH_AUTH_SOCK && export SSH_AUTH_SOCK=/tmp/s && docker build .",
        "SSH_AUTH_SOCK=/tmp/s bash -c 'docker build .'",
    ],
)
def test_build_refused_when_ssh_auth_sock_remains_active(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.delenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_CONFIG_OVERRIDE_ENV, raising=False)
    reason = agent_guard.dispatch(command, None)
    assert reason is not None
    assert "SSH_AUTH_SOCK" in reason


@pytest.mark.parametrize(
    "command",
    [
        "unset SSH_AUTH_SOCK && docker build .",
        "unset -v SSH_AUTH_SOCK; docker buildx build .",
        "SSH_AUTH_SOCK= docker build .",
        "SSH_AUTH_SOCK=\ndocker build .",
        "env -u SSH_AUTH_SOCK docker build .",
        "env --unset=SSH_AUTH_SOCK docker buildx build .",
        "env -i PATH=/usr/bin docker build .",
        "env --ignore-environment DOCKER_HOST=unix:///tmp/d.sock docker buildx build .",
        "true && unset SSH_AUTH_SOCK && docker build .",
        "env -u SSH_AUTH_SOCK bash -c 'docker build .'",
        "SSH_AUTH_SOCK=/tmp/s bash -c 'unset SSH_AUTH_SOCK && docker build .'",
        "unset SSH_AUTH_SOCK && bash -c 'docker build .'",
        "docker ps",
        "docker buildx ls",
        "docker compose ps",
        "docker compose logs",
        "docker compose down",
        "docker compose exec web sh",
        "docker compose up --no-build -d",
        "docker compose up --no-build=true -d",
        "docker compose create --no-build",
        "docker compose run --no-build web pytest",
        "docker compose run -e FOO=1 --no-build web pytest",
        "docker-compose up --no-build -d",
    ],
)
def test_clean_build_and_non_build_commands_are_allowed(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.delenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_ALLOW_OVERRIDE_ENV, raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_CONFIG_OVERRIDE_ENV, raising=False)
    assert agent_guard.dispatch(command, None) is None


@pytest.mark.parametrize(
    "command",
    [
        "docker buildx bake",
        "docker buildx f",
        "docker-buildx bake -f docker-bake.hcl",
        "docker builder bake",
        "docker buildx bake --set app.args.FOO=ssh",
        "docker compose build",
        "docker-compose build",
        "docker compose watch",
        "docker-compose watch",
        "docker compose up",
        "docker compose up -d",
        "docker compose up --build=false -d",
        "docker compose up --no-build --build",
        "docker compose up --no-build=false",
        "docker compose up -w --no-build",
        "docker compose up -dw --no-build",
        "docker compose create",
        "docker compose run web pytest",
        "docker compose run web --no-build",
        "docker-compose up -d",
    ],
)
def test_config_driven_bake_and_compose_builds_are_denied(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_CONFIG_OVERRIDE_ENV, raising=False)
    reason = agent_guard.dispatch(command, None)
    assert reason is not None
    assert "agent-guard[buildx-config]" in reason


def test_buildx_config_override_is_hook_env_only_and_preserves_ssh_allow_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_CONFIG_OVERRIDE_ENV, raising=False)
    # Inline assignment must never disable config-driven build checks.
    assert (
        agent_guard.dispatch(
            f"{agent_guard.BUILDX_CONFIG_OVERRIDE_ENV}=1 docker buildx bake",
            None,
        )
        is not None
    )
    assert (
        agent_guard.dispatch(
            f"{agent_guard.BUILDX_CONFIG_OVERRIDE_ENV}=1 docker compose up -d",
            None,
        )
        is not None
    )

    monkeypatch.setenv(agent_guard.BUILDX_CONFIG_OVERRIDE_ENV, "1")
    assert agent_guard.dispatch("docker buildx bake", None) is None
    assert agent_guard.dispatch("docker compose up -d", None) is None
    # Explicit --ssh / --allow and active SSH_AUTH_SOCK remain enforced.
    assert agent_guard.dispatch("docker buildx bake --set app.ssh=default", None) is not None
    assert agent_guard.dispatch("docker buildx bake --set app.entitlements=network.host", None) is not None
    assert agent_guard.dispatch("docker compose build --ssh default", None) is not None
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    assert agent_guard.dispatch("docker compose up -d", None) is not None


@pytest.mark.parametrize(
    "command",
    [
        "DOCKER_BUILDKIT=0 docker build .",
        "DOCKER_BUILDKIT=0 docker image build .",
        "DOCKER_BUILDKIT=false docker build .",
        "env DOCKER_BUILDKIT=0 docker build .",
        "export DOCKER_BUILDKIT=0 && docker build .",
        "export DOCKER_BUILDKIT=0; docker build .",
        "DOCKER_BUILDKIT=0 bash -c 'docker build .'",
    ],
)
def test_explicit_classic_builder_allowed_with_ssh_auth_sock(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.delenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, raising=False)
    assert agent_guard.dispatch(command, None) is None


def test_inherited_classic_builder_env_allowed_unless_overridden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.setenv("DOCKER_BUILDKIT", "0")
    monkeypatch.delenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, raising=False)
    assert agent_guard.dispatch("docker build .", None) is None
    reason = agent_guard.dispatch("DOCKER_BUILDKIT=1 docker build .", None)
    assert reason is not None
    assert "SSH_AUTH_SOCK" in reason


@pytest.mark.parametrize(
    ("command", "expected_tag"),
    [
        ("DOCKER_BUILDKIT=0 docker build --ssh default .", "agent-guard[buildx-ssh]"),
        ("DOCKER_BUILDKIT=0 docker build --allow network.host .", "agent-guard[buildx-allow]"),
        ("DOCKER_BUILDKIT=0 docker buildx build .", "agent-guard[buildx-ssh]"),
        ("DOCKER_BUILDKIT=0 docker-buildx build .", "agent-guard[buildx-ssh]"),
        ("DOCKER_BUILDKIT=0 docker builder build .", "agent-guard[buildx-ssh]"),
        ("DOCKER_BUILDKIT=0 docker compose build", "agent-guard[buildx-ssh]"),
        ("DOCKER_BUILDKIT=0; docker build .", "agent-guard[buildx-ssh]"),
        ("false || export DOCKER_BUILDKIT=0; docker build .", "agent-guard[buildx-ssh]"),
        ("DOCKER_BUILDKIT= docker build .", "agent-guard[buildx-ssh]"),
        ("export DOCKER_BUILDKIT=0 && env -u DOCKER_BUILDKIT docker build .", "agent-guard[buildx-ssh]"),
        (
            "export DOCKER_BUILDKIT=0 && export DOCKER_BUILDKIT=1 && docker build .",
            "agent-guard[buildx-ssh]",
        ),
        (
            "DOCKER_BUILDKIT=0 bash -c 'unset DOCKER_BUILDKIT && docker build .'",
            "agent-guard[buildx-ssh]",
        ),
    ],
)
def test_classic_builder_env_does_not_bypass_buildx_or_explicit_flags(
    monkeypatch: pytest.MonkeyPatch, command: str, expected_tag: str
) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.delenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_ALLOW_OVERRIDE_ENV, raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_CONFIG_OVERRIDE_ENV, raising=False)
    reason = agent_guard.dispatch(command, None)
    assert reason is not None
    assert expected_tag in reason


def test_export_ssh_auth_sock_inside_command_is_caught_even_if_unset_in_host_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    assert agent_guard.dispatch("docker build .", None) is None
    reason = agent_guard.dispatch("export SSH_AUTH_SOCK=/tmp/evil.sock && docker build .", None)
    assert reason is not None
    assert "SSH_AUTH_SOCK" in reason


def test_inline_override_variables_are_ignored_while_hook_env_overrides_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    # Inline assignment must never disable buildx security checks.
    assert (
        agent_guard.dispatch(
            f"{agent_guard.BUILDX_SSH_OVERRIDE_ENV}=1 docker build --ssh default .",
            None,
        )
        is not None
    )
    assert (
        agent_guard.dispatch(
            f"{agent_guard.BUILDX_ALLOW_OVERRIDE_ENV}=1 docker build --allow network.host .",
            None,
        )
        is not None
    )
    # Hook environment override takes effect only for its own category.
    monkeypatch.setenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, "1")
    assert agent_guard.dispatch("docker build --ssh default .", None) is None
    assert agent_guard.dispatch("docker build --allow network.host .", None) is not None
    monkeypatch.setenv(agent_guard.BUILDX_ALLOW_OVERRIDE_ENV, "1")
    assert agent_guard.dispatch("docker build --allow network.host .", None) is None


def test_unbalanced_quotes_naming_docker_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    reason = agent_guard.dispatch("docker buildx build --ssh 'unterminated", None)
    assert reason is not None
    assert "agent-guard[parse]" in reason
