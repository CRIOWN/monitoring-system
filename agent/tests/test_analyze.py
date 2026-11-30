"""????????????????? LLM JSON ???"""

import json

import pytest
from fastapi.testclient import TestClient

from log_agent.api.app import create_app
from llm_client import ChatResult, LlmError
from log_agent.corpus import prepare_corpus
from log_query import LogLine, LogQueryRequest, LogQueryResult


class FakeLlm:
    def __init__(self, content=None, error=None):
        self.content = content
        self.error = error
        self.calls = []

    def chat(self, messages, *, json_mode=False):
        self.calls.append({"messages": messages, "json_mode": json_mode})
        if self.error is not None:
            raise self.error
        return ChatResult(content=self.content, model="demo", input_tokens=1, output_tokens=1)


class FakeLogQueryPort:
    def __init__(self, result=None, error=None):
        self.result = result or LogQueryResult(lines=[], truncated=False)
        self.error = error
        self.seen = []

    def query(self, request):
        self.seen.append(request)
        if self.error is not None:
            raise self.error
        return self.result


def test_prepare_corpus_drops_empty_lines_and_caps_chars():
    text = "\n\nline-a\n\n" + ("x" * 100)
    corpus, truncated = prepare_corpus(text, max_chars=20)
    assert "\n\n" not in corpus
    assert truncated is True
    assert len(corpus) <= 20


def test_prepare_corpus_samples_repeated_stack_signatures():
    block = "java.lang.NullPointerException\n    at Foo.bar(Foo.java:1)\n"
    text = block * 8
    corpus, truncated = prepare_corpus(text, max_chars=50_000, max_per_signature=2)
    assert corpus.count("NullPointerException") == 2
    assert truncated is True


def test_analyze_skips_llm_when_no_logs():
    from log_agent.analyzer import LogAnalyzer

    llm = FakeLlm(content="{}")
    analyzer = LogAnalyzer(llm=llm, log_query_port=FakeLogQueryPort())
    report = analyzer.analyze(log_text=None, query=LogQueryRequest(service="gateway"), question=None)
    assert report.llm_skipped is True
    assert llm.calls == []
    assert report.queried_line_count == 0


def test_analyze_sends_corpus_in_json_mode():
    from log_agent.analyzer import LogAnalyzer

    llm = FakeLlm(
        content=json.dumps(
            {
                "summary": "NPE",
                "suspected_cause": "null foo",
                "evidence": ["NullPointerException"],
                "recommendations": ["check Foo"],
                "confidence": "high",
            }
        )
    )
    port = FakeLogQueryPort(
        result=LogQueryResult(
            lines=[LogLine(timestamp="t", message="NullPointerException at Foo")],
            truncated=False,
        )
    )
    analyzer = LogAnalyzer(llm=llm, log_query_port=port)
    report = analyzer.analyze(
        log_text="pasted boom",
        query=LogQueryRequest(service="gateway"),
        question=None,
    )
    assert report.summary == "NPE"
    assert report.confidence == "high"
    assert report.llm_skipped is False
    assert llm.calls[0]["json_mode"] is True
    user_content = llm.calls[0]["messages"][1].content
    assert "pasted boom" in user_content
    assert "NullPointerException at Foo" in user_content


def test_analyze_bad_json_raises_readable_error():
    from log_agent.analyzer import AnalysisError, LogAnalyzer

    llm = FakeLlm(content="not-json")
    analyzer = LogAnalyzer(llm=llm, log_query_port=FakeLogQueryPort())
    with pytest.raises(AnalysisError):
        analyzer.analyze(log_text="boom", query=None, question=None)


def test_api_analyze_requires_text_or_selector():
    app = create_app(log_query_port=FakeLogQueryPort(), llm_client=FakeLlm(content="{}"))
    response = TestClient(app).post("/api/logs/analyze", json={"question": "why"})
    assert response.status_code == 400


def test_api_analyze_ok():
    llm = FakeLlm(
        content=json.dumps(
            {
                "summary": "ok",
                "suspected_cause": "x",
                "evidence": ["e"],
                "recommendations": ["r"],
                "confidence": "medium",
            }
        )
    )
    app = create_app(log_query_port=FakeLogQueryPort(), llm_client=llm)
    response = TestClient(app).post("/api/logs/analyze", json={"log_text": "ERROR boom"})
    assert response.status_code == 200
    assert response.json()["summary"] == "ok"
    assert response.json()["llm_skipped"] is False


def test_api_analyze_llm_failure_is_502():
    llm = FakeLlm(error=LlmError("vendor down"))
    app = create_app(log_query_port=FakeLogQueryPort(), llm_client=llm)
    response = TestClient(app).post("/api/logs/analyze", json={"log_text": "ERROR boom"})
    assert response.status_code == 502
