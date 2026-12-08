import asyncio
import contextlib
import ipaddress
import re
import threading
import time
from collections.abc import Callable
from enum import StrEnum
from urllib.parse import urlsplit

from aiolimiter import AsyncLimiter
from httpx import AsyncClient, Timeout, TimeoutException
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from .utils.secret import normalize_api_key


def is_loopback_url(url: str) -> bool:
    """Recognize literal loopback hosts without DNS resolution."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


class LLMErrorKind(StrEnum):
    """LLM 请求失败的分类, 用于区分"只是慢"和"真的失败", 并决定是否可以重试."""

    TIMEOUT = "timeout"
    AUTH = "auth"
    BAD_REQUEST = "bad_request"
    RATE_LIMIT = "rate_limit"
    SERVER = "server"
    NETWORK = "network"
    EMPTY = "empty"
    CONTENT_FILTER = "content_filter"
    UNKNOWN = "unknown"


_RETRYABLE_KINDS = frozenset(
    {
        LLMErrorKind.TIMEOUT,
        LLMErrorKind.RATE_LIMIT,
        LLMErrorKind.SERVER,
        LLMErrorKind.NETWORK,
        LLMErrorKind.EMPTY,
    }
)
_STREAM_FALLBACK_KINDS = frozenset({LLMErrorKind.BAD_REQUEST, LLMErrorKind.UNKNOWN, LLMErrorKind.EMPTY})
_STREAM_UNSUPPORTED_HINTS = (
    "does not support stream",
    "doesn't support stream",
    "not support stream",
    "stream is not supported",
    "streaming is not supported",
    "stream not supported",
    "unsupported stream",
    "streaming is unsupported",
    "不支持流式",
    "流式输出不支持",
    "流式不支持",
)


class LLMError(Exception):
    """LLM 请求失败时抛出, 携带可分类的错误信息, 便于区分超时与真正的失败."""

    def __init__(
        self,
        kind: LLMErrorKind,
        detail: str = "",
        *,
        status: int | None = None,
        elapsed: float = 0.0,
        partial_chars: int = 0,
    ):
        super().__init__(detail or str(kind))
        self.kind = kind
        self.detail = detail.strip()
        self.status = status
        self.elapsed = elapsed
        self.partial_chars = partial_chars

    @property
    def retryable(self) -> bool:
        return self.kind in _RETRYABLE_KINDS

    @property
    def should_fallback_to_non_stream(self) -> bool:
        if self.kind in _STREAM_FALLBACK_KINDS:
            return True
        if self.kind in (LLMErrorKind.AUTH, LLMErrorKind.CONTENT_FILTER, LLMErrorKind.RATE_LIMIT):
            return False
        detail = self.detail.lower()
        return any(hint in detail for hint in _STREAM_UNSUPPORTED_HINTS)

    def message(self) -> str:
        if self.kind is LLMErrorKind.TIMEOUT:
            text = f"LLM 请求超时: 已等待 {self.elapsed:.0f}s 仍未完成"
            if self.partial_chars:
                text += f", 已接收 {self.partial_chars} 字但输出中断"
            return f"{text} (可能只是模型较慢, 可调大 LLM 读取超时)"
        if self.kind is LLMErrorKind.AUTH:
            return f"LLM 鉴权失败({self.status}): 请检查 API Key 与模型权限"
        if self.kind is LLMErrorKind.RATE_LIMIT:
            return f"LLM 触发限流({self.status}): {self.detail}" if self.detail else "LLM 触发限流"
        if self.kind is LLMErrorKind.NETWORK:
            return f"LLM 网络连接失败: {self.detail}" if self.detail else "LLM 网络连接失败"
        if self.kind is LLMErrorKind.SERVER:
            return f"LLM 服务端异常({self.status}): {self.detail}" if self.detail else "LLM 服务端异常"
        if self.kind is LLMErrorKind.BAD_REQUEST:
            return f"LLM 请求被拒绝({self.status}): {self.detail}" if self.detail else "LLM 请求被拒绝"
        if self.kind is LLMErrorKind.EMPTY:
            return f"LLM 未返回有效内容: {self.detail}" if self.detail else "LLM 未返回有效内容"
        if self.kind is LLMErrorKind.CONTENT_FILTER:
            status = f"({self.status})" if self.status else ""
            detail = f": {self.detail}" if self.detail else ""
            return f"LLM 内容审核拦截{status}{detail} 建议更换模型/服务商或调整提示词"
        return f"LLM 请求异常: {self.detail}" if self.detail else "LLM 请求异常"

    def brief(self) -> str:
        if self.kind is LLMErrorKind.TIMEOUT:
            text = f"LLM 请求超时(已等待 {self.elapsed:.0f}s)"
            if self.partial_chars:
                text += f", 已接收 {self.partial_chars} 字"
            return text
        return self.message()


def _exception_detail(exc: Exception) -> str:
    """展开异常因果链, 避免 SDK 的 "Connection error." 把底层原因完全掩盖."""
    parts: list[str] = []
    cur: BaseException | None = exc
    while cur is not None and len(parts) < 4:
        text = str(cur).strip().replace("\n", " ")
        if text:
            item = f"{type(cur).__name__}: {text}" if parts else text
            if item not in parts:
                parts.append(item)
        cur = cur.__cause__ or cur.__context__
    text = " ← ".join(parts)
    return text[:300] if len(text) > 300 else text


def classify_llm_exception(exc: Exception, *, elapsed: float = 0.0, partial_chars: int = 0) -> LLMError:
    """将底层异常归类, 避免把"超时(可能只是慢)"和其他真正的失败混为一谈."""
    if isinstance(exc, LLMError):
        return exc
    detail = _exception_detail(exc)
    status = getattr(exc, "status_code", None)

    # APITimeoutError 是 APIConnectionError 的子类, 必须先判断超时
    if isinstance(exc, (APITimeoutError, TimeoutException)):
        return LLMError(LLMErrorKind.TIMEOUT, detail, elapsed=elapsed, partial_chars=partial_chars)
    if isinstance(exc, APIConnectionError):
        return LLMError(LLMErrorKind.NETWORK, detail, elapsed=elapsed, partial_chars=partial_chars)
    if isinstance(exc, APIStatusError):
        if status in (401, 403):
            kind = LLMErrorKind.AUTH
        elif status == 408:
            return LLMError(LLMErrorKind.TIMEOUT, detail, status=status, elapsed=elapsed, partial_chars=partial_chars)
        elif status == 429:
            kind = LLMErrorKind.RATE_LIMIT
        elif status == 451:
            kind = LLMErrorKind.CONTENT_FILTER
        elif status is not None and status >= 500:
            kind = LLMErrorKind.SERVER
        else:
            kind = LLMErrorKind.BAD_REQUEST
        return LLMError(kind, detail, status=status, elapsed=elapsed, partial_chars=partial_chars)
    return LLMError(LLMErrorKind.UNKNOWN, detail, elapsed=elapsed, partial_chars=partial_chars)


def _extract_reasoning_len(message: object, text: str | None) -> int:
    """统计思考字数, 兼容 reasoning_content / reasoning / <think> 三种形态."""
    n = 0
    if message is not None:
        for attr in ("reasoning_content", "reasoning"):
            val = getattr(message, attr, None)
            if isinstance(val, str) and len(val) > n:
                n = len(val)
        extra = getattr(message, "model_extra", None)
        if isinstance(extra, dict):
            val = extra.get("reasoning_content")
            if isinstance(val, str) and len(val) > n:
                n = len(val)
    if not n and text:
        think_match = re.search(r"<think>(.*?)</think>", text, flags=re.DOTALL)
        if think_match:
            n = len(think_match.group(1))
    return n


def _clean_and_validate_text(text: str | None, *, elapsed: float, partial_chars: int, reasoning_chars: int = 0) -> str:
    cleaned = text or ""
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL)
    if not cleaned.strip():
        detail = "模型返回内容为空"
        if reasoning_chars:
            detail = f"模型只输出了 {reasoning_chars} 字思考内容, 未返回正文"
        raise LLMError(LLMErrorKind.EMPTY, detail, elapsed=elapsed, partial_chars=partial_chars)
    return cleaned


class LLMClient:
    # fork 适配：默认非流式（本机模型的深度思考靠服务端 --reasoning-budget，
    # 且现有思考/本机测试以非流式 mock 为契约）；流式代码与降级机制保留，需要时打开开关即可。
    DEFAULT_STREAM = False
    MAX_TIMEOUT_BOOST = 1
    NON_STREAM_TIMEOUT_FACTOR = 2.0
    PROGRESS_LOG_INTERVAL = 30.0
    STREAM_FALLBACK_COOLDOWN = 600.0

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,  # https://api.openai.com/v1
        proxy: str | None = None,
        timeout: Timeout,
        rate: tuple[float, float],
    ):
        local = is_loopback_url(base_url)
        # 本机保留空 Key 兜底；云端 Key 归一化（去换行/引号/Bearer 前缀），避免非法请求头
        key = (api_key or "local") if local else normalize_api_key(api_key)
        self.client = AsyncOpenAI(
            api_key=key,
            base_url=str(base_url).strip(),
            http_client=AsyncClient(
                proxy=None if local else proxy,
                trust_env=not local,
                timeout=timeout,
                follow_redirects=not local,
            ),
            timeout=timeout,
            max_retries=0,
        )
        self._timeout = timeout
        self.limiter = AsyncLimiter(*rate)
        self.last_error: Exception | None = None
        self.last_error_type: str | None = None
        self.last_reasoning_len: int = 0
        self._closed = False
        self._close_requested = False
        self._active_requests = 0
        self._active_lock = asyncio.Lock()
        self._lease_lock = threading.Lock()
        self._leases = 0
        self._stream_lock = threading.Lock()
        self._stream_disabled: dict[str, float] = {}

    def retain(self) -> None:
        with self._lease_lock:
            if self._closed:
                raise RuntimeError("LLM 客户端已关闭")
            self._leases += 1

    async def release(self) -> None:
        with self._lease_lock:
            if self._leases > 0:
                self._leases -= 1
        if self._close_requested:
            await self._close_if_idle()

    def _lease_count(self) -> int:
        with self._lease_lock:
            return self._leases

    async def _begin_request(self) -> None:
        async with self._active_lock:
            if self._closed:
                raise RuntimeError("LLM 客户端已关闭")
            self._active_requests += 1

    async def _end_request(self) -> None:
        async with self._active_lock:
            self._active_requests = max(self._active_requests - 1, 0)

    async def _is_idle(self) -> bool:
        async with self._active_lock:
            return self._active_requests == 0 and self._lease_count() == 0

    async def _close_if_idle(self) -> bool:
        if self._closed:
            return True
        async with self._active_lock:
            if self._active_requests > 0:
                return False
        with self._lease_lock:
            if self._closed:
                return True
            if self._leases > 0:
                return False
            self._closed = True
        self._close_requested = True
        with contextlib.suppress(Exception):
            await self.client.close()
        return True

    async def close_when_idle(self, *, poll_interval: float = 0.2) -> None:
        self._close_requested = True
        while not await self._close_if_idle():
            await asyncio.sleep(poll_interval)

    async def close(self) -> None:
        if self._closed:
            return
        self._close_requested = True
        self._closed = True
        with contextlib.suppress(Exception):
            await self.client.close()

    def _stream_enabled(self, model: str) -> bool:
        now = time.monotonic()
        with self._stream_lock:
            disabled_until = self._stream_disabled.get(model)
            if disabled_until is None:
                return True
            if now < disabled_until:
                return False
            self._stream_disabled.pop(model, None)
            return True

    def _disable_stream(self, model: str) -> None:
        with self._stream_lock:
            self._stream_disabled[model] = time.monotonic() + self.STREAM_FALLBACK_COOLDOWN

    def _scale_timeout(self, factor: float) -> Timeout | None:
        base = self._timeout
        if base is None:
            # 调用方未配置超时时沿用客户端默认值（本机 mock/部分云端场景）
            return None

        def scale(value: float | None) -> float | None:
            return None if value is None else value * factor

        return Timeout(
            connect=scale(base.connect),
            read=scale(base.read),
            write=scale(base.write),
            pool=scale(base.pool),
        )

    def _attempt_timeout(self, *, stream: bool, timeout_boost: int) -> Timeout | None:
        factor = 1.0
        if not stream:
            factor *= self.NON_STREAM_TIMEOUT_FACTOR
        if timeout_boost > 0:
            factor *= 2.0**timeout_boost
        if factor == 1.0:
            return None
        return self._scale_timeout(factor)

    async def _request_stream(
        self,
        kwargs: dict,
        *,
        started: float,
        partial: list[str],
        log_fn: Callable[[str], None],
    ) -> tuple[str, int]:
        stream = await self.client.chat.completions.create(**kwargs, stream=True)
        next_progress_log = self.PROGRESS_LOG_INTERVAL
        reasoning_chars = 0
        try:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                reasoning = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
                if reasoning:
                    reasoning_chars += len(reasoning)
                content = getattr(delta, "content", None)
                if content:
                    partial.append(content)
                elapsed = time.monotonic() - started
                if elapsed >= next_progress_log:
                    detail = f"已接收 {len(''.join(partial))} 字"
                    if reasoning_chars:
                        detail += f", 已思考 {reasoning_chars} 字"
                    log_fn(f"⚠️ LLM 仍在输出 (已等待 {elapsed:.0f}s, {detail})")
                    next_progress_log = elapsed + self.PROGRESS_LOG_INTERVAL
        finally:
            with contextlib.suppress(Exception):
                await stream.close()
        text = "".join(partial)
        return (
            _clean_and_validate_text(
                text, elapsed=time.monotonic() - started, partial_chars=len(text), reasoning_chars=reasoning_chars
            ),
            reasoning_chars,
        )

    async def _request(
        self,
        *,
        model: str,
        messages: list[ChatCompletionMessageParam],
        temperature: float,
        extra_body: object | None,
        stream: bool,
        timeout: Timeout | None,
        log_fn: Callable[[str], None],
    ) -> tuple[str, int]:
        kwargs: dict = {"model": model, "messages": messages, "temperature": temperature}
        if extra_body is not None:
            kwargs["extra_body"] = extra_body
        if timeout is not None:
            kwargs["timeout"] = timeout

        started = time.monotonic()
        partial: list[str] = []
        try:
            if stream:
                return await self._request_stream(kwargs, started=started, partial=partial, log_fn=log_fn)
            chat = await self.client.chat.completions.create(**kwargs)
            message = chat.choices[0].message if chat.choices else None
            text = message.content if message else None
            reasoning_chars = _extract_reasoning_len(message, text)
        except Exception as e:
            raise classify_llm_exception(
                e, elapsed=time.monotonic() - started, partial_chars=len("".join(partial))
            ) from e
        return (
            _clean_and_validate_text(
                text, elapsed=time.monotonic() - started, partial_chars=0, reasoning_chars=reasoning_chars
            ),
            reasoning_chars,
        )

    async def ask(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.8,
        max_try: int,
        log_fn: Callable[[str], None] = lambda _: None,
        extra_body: object | None = None,
        request_timeout: float | None = None,
    ) -> str | None:
        """请求模型并返回正文; 失败写 last_error/last_error_type 并返回 None（保持 fork 调用契约）.

        改法 A：不自动注入 enable_thinking，extra_body 原样透传，思考完全由调用方开关控制，
        避免关掉本机 --reasoning-budget 的深度思考。
        """
        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        attempts = max(1, int(max_try))
        remaining = attempts
        attempt = 0
        wait = 1.0
        timeout_boost = 0
        stream = self.DEFAULT_STREAM and self._stream_enabled(model)
        request_extra_body = extra_body

        try:
            await self._begin_request()
        except RuntimeError as err:
            self.last_error = err
            self.last_error_type = "closed"
            return None
        try:
            while True:
                attempt += 1
                try:
                    async with self.limiter:
                        if request_timeout is not None:
                            req_timeout = Timeout(request_timeout)
                        else:
                            req_timeout = self._attempt_timeout(stream=stream, timeout_boost=timeout_boost)
                        text, reasoning_len = await self._request(
                            model=model,
                            messages=messages,
                            temperature=temperature,
                            extra_body=request_extra_body,
                            stream=stream,
                            timeout=req_timeout,
                            log_fn=log_fn,
                        )
                        self.last_reasoning_len = reasoning_len
                        if reasoning_len > 0:
                            log_fn(f"🧠 思考内容：有（{reasoning_len} 字符）")
                        else:
                            log_fn("🧠 思考内容：无")
                        self.last_error = None
                        self.last_error_type = None
                        return text
                except LLMError as err:
                    if stream and err.should_fallback_to_non_stream:
                        stream = False
                        attempt -= 1
                        self._disable_stream(model)
                        log_fn(f"⚠️ LLM 流式请求不可用, 改用普通请求重试: {err.brief()}")
                        continue
                    remaining -= 1
                    if not err.retryable or remaining <= 0:
                        self.last_error = err
                        self.last_error_type = err.kind.value
                        log_fn(f"❌ LLM API 请求失败（{err.kind.value}）: {err.message()}")
                        return None
                    if err.kind is LLMErrorKind.TIMEOUT and timeout_boost < self.MAX_TIMEOUT_BOOST:
                        timeout_boost += 1
                        log_fn(f"⚠️ {err.brief()}, 加大超时后重试 ({attempt}/{attempts})")
                        continue
                    log_fn(f"⚠️ {err.brief()}, {wait:g}s 后重试 ({attempt}/{attempts})")
                    await asyncio.sleep(wait)
                    wait = min(wait * 2, 16)
        finally:
            await self._end_request()
