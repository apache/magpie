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


@pytest.mark.parametrize(
    "command",
    [
        "docker build --ssh default .",
        "docker build --ssh=default .",
        "docker -H unix:///tmp/docker.sock build . --ssh default",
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
        "docker buildx bake",
        "docker compose build",
        "docker compose up --build",
        "docker compose up --build=true -d",
        "docker-compose build",
        "docker-compose up --build",
        "docker -c myctx buildx build .",
        "env -i DOCKER_HOST=unix:///tmp/d.sock SSH_AUTH_SOCK=/tmp/evil docker build .",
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
        "docker compose up -d",
        "docker compose up --build=false -d",
        "env -u SSH_AUTH_SOCK docker buildx bake --set app.args.FOO=ssh",
    ],
)
def test_clean_build_and_non_build_commands_are_allowed(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent.sock")
    monkeypatch.delenv(agent_guard.BUILDX_SSH_OVERRIDE_ENV, raising=False)
    monkeypatch.delenv(agent_guard.BUILDX_ALLOW_OVERRIDE_ENV, raising=False)
    assert agent_guard.dispatch(command, None) is None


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
