"""LlmClient??? OpenAI ?????????????"""

import pytest

from llm_client import ChatMessage, LlmClient, LlmConfig, LlmError


class FakeCompletions:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeChat:
    def __init__(self, completions):
        self.completions = completions


class FakeOpenAI:
    def __init__(self, completions):
        self.chat = FakeChat(completions)


class FakeChoiceMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeChoiceMessage(content)


class FakeUsage:
    def __init__(self, prompt_tokens=3, completion_tokens=5):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens


class FakeResponse:
    def __init__(self, content, model="gpt-4o-mini"):
        self.choices = [FakeChoice(content)]
        self.model = model
        self.usage = FakeUsage()


def test_from_env_raises_when_api_key_missing(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "http://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "demo")
    with pytest.raises(LlmError) as exc:
        LlmConfig.from_env()
    assert "LLM_API_KEY" in str(exc.value)


def test_chat_sends_messages_and_returns_content():
    completions = FakeCompletions([FakeResponse("hello world")])
    client = LlmClient(
        LlmConfig(base_url="http://example.invalid/v1", api_key="k", model="demo"),
        openai_client=FakeOpenAI(completions),
    )
    result = client.chat([ChatMessage(role="user", content="ping")])
    assert result.content == "hello world"
    assert result.model == "demo"
    assert result.input_tokens == 3
    assert result.output_tokens == 5
    call = completions.calls[0]
    assert call["model"] == "demo"
    assert call["messages"] == [{"role": "user", "content": "ping"}]
    assert "response_format" not in call


def test_json_mode_sets_response_format():
    completions = FakeCompletions([FakeResponse('{"ok": true}')])
    client = LlmClient(
        LlmConfig(base_url="http://example.invalid/v1", api_key="k", model="demo"),
        openai_client=FakeOpenAI(completions),
    )
    client.chat([ChatMessage(role="user", content="json")], json_mode=True)
    assert completions.calls[0]["response_format"] == {"type": "json_object"}


def test_retries_once_on_server_error_then_succeeds():
    error = Exception("503")
    error.status_code = 503
    completions = FakeCompletions([error, FakeResponse("recovered")])
    client = LlmClient(
        LlmConfig(base_url="http://example.invalid/v1", api_key="k", model="demo"),
        openai_client=FakeOpenAI(completions),
    )
    result = client.chat([ChatMessage(role="user", content="ping")])
    assert result.content == "recovered"
    assert len(completions.calls) == 2


def test_raises_llm_error_after_retry_exhausted():
    err1 = Exception("429")
    err1.status_code = 429
    err2 = Exception("429")
    err2.status_code = 429
    completions = FakeCompletions([err1, err2])
    client = LlmClient(
        LlmConfig(base_url="http://example.invalid/v1", api_key="k", model="demo"),
        openai_client=FakeOpenAI(completions),
    )
    with pytest.raises(LlmError):
        client.chat([ChatMessage(role="user", content="ping")])
    assert len(completions.calls) == 2
