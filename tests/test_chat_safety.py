"""Exercise real guard decoding and pipeline with controlled provider responses."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.chatbot import guardrails, pipeline


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def controlled_guards(monkeypatch):
    for name in ("is_prompt_injection", "violates_content_policy", "violates_output_policy"):
        monkeypatch.setattr(pipeline, name, AsyncMock(return_value=False))


def provider_response(monkeypatch, content):
    create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )
    )
    monkeypatch.setattr(guardrails.guardrail_client.chat.completions, "create", create)
    return create


@pytest.mark.parametrize("content", ["garbage", "", None, "NaN", "Infinity", "-0.1", "1.1"])
def test_invalid_injection_verdict_blocks(monkeypatch, content):
    provider_response(monkeypatch, content)
    assert run(guardrails.is_prompt_injection("shirts")) is True


@pytest.mark.parametrize(
    "content",
    [
        "garbage",
        "null",
        "[]",
        "{}",
        '{"violation":"0"}',
        '{"violation":false}',
        '{"violation":2}',
        '{"violation":0,"rationale":123}',
    ],
)
def test_invalid_policy_verdict_blocks(monkeypatch, content):
    provider_response(monkeypatch, content)
    assert run(guardrails.violates_content_policy("shirts")) is True


@pytest.mark.parametrize("stage", ["is_prompt_injection", "violates_content_policy"])
def test_input_guard_failure_stops_agent(monkeypatch, stage):
    monkeypatch.setattr(pipeline, stage, AsyncMock(side_effect=RuntimeError("private failure")))
    agent_run = AsyncMock(return_value=SimpleNamespace(output="unsafe"))
    monkeypatch.setattr(pipeline.agent, "run", agent_run)
    result = run(pipeline.run_chat("shirts"))
    assert result == pipeline._blocked()
    agent_run.assert_not_awaited()


def test_output_guard_failure_discards_reply_and_products(monkeypatch):
    async def respond(message, deps):
        deps.found_products = [{"id": "one"}]
        return SimpleNamespace(output="private unsafe output")

    monkeypatch.setattr(pipeline.agent, "run", respond)
    monkeypatch.setattr(pipeline, "violates_output_policy", AsyncMock(side_effect=TimeoutError))
    assert run(pipeline.run_chat("shirts")) == pipeline._blocked()


@pytest.mark.parametrize("verdict", [True, None, 0, "false"])
def test_output_requires_explicit_safe_boolean(monkeypatch, verdict):
    async def respond(message, deps):
        deps.found_products = [{"id": "one"}]
        return SimpleNamespace(output="generated reply")

    monkeypatch.setattr(pipeline.agent, "run", respond)
    monkeypatch.setattr(pipeline, "violates_output_policy", AsyncMock(return_value=verdict))
    assert run(pipeline.run_chat("shirts")) == pipeline._blocked()


@pytest.mark.parametrize(
    "content,blocked", [("0", False), ("0.49", False), ("0.5", True), ("1", True)]
)
def test_injection_threshold(monkeypatch, content, blocked):
    provider_response(monkeypatch, content)
    assert run(guardrails.is_prompt_injection("shirts")) is blocked


@pytest.mark.parametrize("violation,blocked", [(0, False), (1, True)])
def test_valid_fenced_policy_verdict(monkeypatch, violation, blocked):
    provider_response(
        monkeypatch,
        f'```json\n{{"violation":{violation},"category":null,"rationale":"Test verdict"}}\n```',
    )
    assert run(guardrails.violates_output_policy("shirts")) is blocked


@pytest.mark.parametrize("stage", ["is_prompt_injection", "violates_content_policy"])
def test_positive_input_verdict_never_runs_agent(monkeypatch, stage):
    monkeypatch.setattr(pipeline, stage, AsyncMock(return_value=True))
    agent_run = AsyncMock()
    monkeypatch.setattr(pipeline.agent, "run", agent_run)
    assert run(pipeline.run_chat("shirts")) == pipeline._blocked()
    agent_run.assert_not_awaited()


@pytest.mark.parametrize("stage", ["input", "output", "agent"])
def test_deadlines_cancel_unresponsive_stage(monkeypatch, stage):
    cancelled = []

    async def hang(*args, **kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)

    monkeypatch.setattr(pipeline, "GUARD_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(pipeline, "AGENT_TIMEOUT_SECONDS", 0.01)
    agent_run = AsyncMock(return_value=SimpleNamespace(output="answer"))
    monkeypatch.setattr(pipeline.agent, "run", agent_run)
    if stage == "input":
        monkeypatch.setattr(pipeline, "is_prompt_injection", hang)
    elif stage == "output":
        monkeypatch.setattr(pipeline, "violates_output_policy", hang)
    else:
        monkeypatch.setattr(pipeline.agent, "run", hang)
    result = run(pipeline.run_chat("shirts"))
    assert result["type"] == "text" and result["data"] is None
    if stage != "agent":
        assert result == pipeline._blocked()
    if stage == "input":
        agent_run.assert_not_awaited()
    assert cancelled == [True]


@pytest.mark.parametrize("output", ["", None, 12])
def test_invalid_agent_output_is_not_published(monkeypatch, output):
    monkeypatch.setattr(
        pipeline.agent, "run", AsyncMock(return_value=SimpleNamespace(output=output))
    )
    assert run(pipeline.run_chat("shirts")) == pipeline._blocked()


def test_agent_error_has_no_provider_detail(monkeypatch):
    monkeypatch.setattr(
        pipeline.agent, "run", AsyncMock(side_effect=RuntimeError("private detail"))
    )
    result = run(pipeline.run_chat("shirts"))
    assert result["data"] is None and "private detail" not in result["message"]


def test_blank_message_skips_providers(monkeypatch):
    agent_run = AsyncMock()
    monkeypatch.setattr(pipeline.agent, "run", agent_run)
    assert run(pipeline.run_chat("   ")) == pipeline._EMPTY_MESSAGE_REPLY
    agent_run.assert_not_awaited()
    pipeline.is_prompt_injection.assert_not_awaited()


@pytest.mark.parametrize("response", [SimpleNamespace(choices=[]), None])
def test_empty_provider_response_blocks(monkeypatch, response):
    monkeypatch.setattr(
        guardrails.guardrail_client.chat.completions, "create", AsyncMock(return_value=response)
    )
    assert run(guardrails.is_prompt_injection("shirts")) is True
    assert run(guardrails.violates_output_policy("shirts")) is True
