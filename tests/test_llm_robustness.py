"""批次2：LLM 鲁棒性框架新增测试（改法 A：不自动关思考、失败返回 None）。"""

from types import SimpleNamespace

import httpx
import pytest
from httpx import TimeoutException
from openai import APIStatusError

from mdcx.llm import LLMClient, LLMError, LLMErrorKind, _clean_and_validate_text, classify_llm_exception


def test_classify_timeout_is_distinguished_from_failure():
    err = classify_llm_exception(TimeoutException("read timeout"), elapsed=5.0)
    assert err.kind is LLMErrorKind.TIMEOUT
    assert "可能只是模型较慢" in err.message()
    assert err.retryable is True


def test_classify_451_as_content_filter():
    request = httpx.Request("POST", "https://api.example.test/v1/chat/completions")
    err = classify_llm_exception(
        APIStatusError("prohibited content", response=httpx.Response(451, request=request), body=None)
    )
    assert err.kind is LLMErrorKind.CONTENT_FILTER
    assert err.retryable is False
    assert "审核" in err.message()
    assert "451" in err.message()


def test_empty_error_distinguishes_reasoning_only():
    with pytest.raises(LLMError) as ei:
        _clean_and_validate_text("<think>只有思考</think>", elapsed=1.0, partial_chars=0, reasoning_chars=4)
    assert ei.value.kind is LLMErrorKind.EMPTY
    assert "只输出了 4 字思考" in ei.value.message()


@pytest.mark.asyncio
async def test_ask_failure_returns_none_with_error_type(monkeypatch: pytest.MonkeyPatch):
    client = LLMClient(api_key="mock", base_url="http://127.0.0.1:8080/v1", timeout=None, rate=(1, 1))

    async def fake_create(**kwargs):
        raise TimeoutException("read timeout")

    monkeypatch.setattr(client.client.chat.completions, "create", fake_create)
    text = await client.ask(model="m", system_prompt="s", user_prompt="u", max_try=1)
    assert text is None
    assert client.last_error_type == LLMErrorKind.TIMEOUT.value
    await client.close()


@pytest.mark.asyncio
async def test_ask_preserves_extra_body_verbatim(monkeypatch: pytest.MonkeyPatch):
    """改法 A：调用方显式传的思考开关原样透传，不注入 enable_thinking=False。"""
    client = LLMClient(api_key="mock", base_url="http://127.0.0.1:8080/v1", timeout=None, rate=(1, 1))
    captured = []

    async def fake_create(**kwargs):
        captured.append(kwargs.get("extra_body"))
        choice = SimpleNamespace(message=SimpleNamespace(content="译文", reasoning_content=None))
        return SimpleNamespace(choices=[choice])

    monkeypatch.setattr(client.client.chat.completions, "create", fake_create)
    await client.ask(
        model="m",
        system_prompt="s",
        user_prompt="u",
        max_try=1,
        extra_body={"thinking": {"type": "enabled"}},
    )
    assert captured[-1] == {"thinking": {"type": "enabled"}}
    assert "enable_thinking" not in captured[-1]
    await client.close()


@pytest.mark.asyncio
async def test_ask_retries_empty_once(monkeypatch: pytest.MonkeyPatch):
    """空响应属于瞬时问题，max_try=2 时空一次后应重试拿到正文。"""
    client = LLMClient(api_key="mock", base_url="http://127.0.0.1:8080/v1", timeout=None, rate=(1, 1))
    calls = []

    async def fake_create(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            choice = SimpleNamespace(message=SimpleNamespace(content="  ", reasoning_content=None))
        else:
            choice = SimpleNamespace(message=SimpleNamespace(content="译文", reasoning_content=None))
        return SimpleNamespace(choices=[choice])

    monkeypatch.setattr(client.client.chat.completions, "create", fake_create)
    text = await client.ask(model="m", system_prompt="s", user_prompt="u", max_try=2)
    assert text == "译文"
    assert len(calls) == 2
    await client.close()
