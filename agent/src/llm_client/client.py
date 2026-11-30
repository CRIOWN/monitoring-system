"""通用 LLM 接入：只负责对话，不感知日志或业务智能体。"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)


class LlmError(Exception):
    """调用模型失败或配置不完整。"""


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True)
class ChatResult:
    content: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class LlmConfig:
    base_url: str
    api_key: str
    model: str
    timeout_seconds: float = 60.0

    @classmethod
    def from_env(cls) -> LlmConfig:
        """从环境变量读取接入配置；缺密钥时立即失败，避免带着空 key 打到厂商。"""
        api_key = os.environ.get("LLM_API_KEY", "").strip()
        if not api_key:
            raise LlmError("LLM_API_KEY is missing")
        base_url = os.environ.get("LLM_BASE_URL", "").strip()
        if not base_url:
            raise LlmError("LLM_BASE_URL is missing")
        model = os.environ.get("LLM_MODEL", "").strip()
        if not model:
            raise LlmError("LLM_MODEL is missing")
        timeout_raw = os.environ.get("LLM_TIMEOUT_SECONDS", "60").strip() or "60"
        try:
            timeout_seconds = float(timeout_raw)
        except ValueError as exc:
            raise LlmError("LLM_TIMEOUT_SECONDS must be a number") from exc
        return cls(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout_seconds=timeout_seconds,
        )


def _is_retryable(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        return False
    return status == 429 or status >= 500


class LlmClient:
    """OpenAI 兼容 Chat Completions 客户端。后续智能体应只依赖本类，不要直连厂商 SDK。"""

    def __init__(self, config: LlmConfig, *, openai_client=None):
        self._config = config
        if openai_client is None:
            from openai import OpenAI

            openai_client = OpenAI(
                base_url=config.base_url,
                api_key=config.api_key,
                timeout=config.timeout_seconds,
                # 重试由本类控制：429/5xx 再试一次，避免 SDK 默认多次重试叠在一起。
                max_retries=0,
            )
        self._openai = openai_client

    def chat(self, messages: list[ChatMessage], *, json_mode: bool = False) -> ChatResult:
        if not messages:
            raise LlmError("messages must not be empty")
        payload = {
            "model": self._config.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        last_error: BaseException | None = None
        started = time.perf_counter()
        # attempts=0 首次，attempts=1 为允许的那一次重试。
        for attempt in range(2):
            try:
                response = self._openai.chat.completions.create(**payload)
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                content = _content_from_response(response)
                usage = getattr(response, "usage", None)
                input_tokens = getattr(usage, "prompt_tokens", None) if usage else None
                output_tokens = getattr(usage, "completion_tokens", None) if usage else None
                logger.info(
                    "llm chat ok model=%s json_mode=%s elapsed_ms=%s input_tokens=%s output_tokens=%s",
                    self._config.model,
                    json_mode,
                    elapsed_ms,
                    input_tokens,
                    output_tokens,
                )
                return ChatResult(
                    content=content,
                    model=self._config.model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
            except Exception as exc:
                last_error = exc
                if attempt == 0 and _is_retryable(exc):
                    logger.warning(
                        "llm chat retryable error model=%s status=%s: %s",
                        self._config.model,
                        getattr(exc, "status_code", None),
                        exc,
                    )
                    continue
                logger.warning("llm chat failed model=%s: %s", self._config.model, exc)
                raise LlmError(f"llm chat failed: {exc}") from exc

        raise LlmError(f"llm chat failed: {last_error}") from last_error


def _content_from_response(response) -> str:
    choices = getattr(response, "choices", None) or []
    if not choices:
        raise LlmError("llm returned no choices")
    message = getattr(choices[0], "message", None)
    content = getattr(message, "content", None) if message is not None else None
    if not isinstance(content, str) or not content:
        raise LlmError("llm returned empty content")
    return content
