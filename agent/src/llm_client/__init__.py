# 通用模型接入，禁止依赖 log_query / log_agent。

from llm_client.client import ChatMessage, ChatResult, LlmClient, LlmConfig, LlmError

__all__ = [
    "ChatMessage",
    "ChatResult",
    "LlmClient",
    "LlmConfig",
    "LlmError",
]
