"""LogAnalyzer 在送进 LLM 前可选拼上本地源码片段。"""

import json
from pathlib import Path

from llm_client import ChatResult
from log_agent.analyzer import LogAnalyzer
from log_agent.code_lookup import CodeLookupConfig, LocalJavaCodeLookup
from log_query import LogQueryRequest, LogQueryResult


class FakeLlm:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def chat(self, messages, *, json_mode=False):
        self.calls.append({"messages": messages, "json_mode": json_mode})
        return ChatResult(content=self.content, model="demo", input_tokens=1, output_tokens=1)


class FakeLogQueryPort:
    def query(self, request):
        return LogQueryResult(lines=[], truncated=False)


_OK_JSON = json.dumps(
    {
        "summary": "ok",
        "suspected_cause": "x",
        "evidence": ["e"],
        "recommendations": ["r"],
        "confidence": "low",
    }
)


def _ok_llm():
    return FakeLlm(_OK_JSON)


def test_analyze_includes_source_snippets_when_lookup_enabled(tmp_path: Path):
    java = tmp_path / "src/main/java/com/example/foo/Bar.java"
    java.parent.mkdir(parents=True)
    java.write_text("\n".join(f"src-{i}" for i in range(1, 16)) + "\n", encoding="utf-8")
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=True,
            context_lines=1,
            max_frames=5,
            max_chars=8000,
            services={"example-service": str(tmp_path)},
        )
    )
    llm = _ok_llm()
    analyzer = LogAnalyzer(llm=llm, log_query_port=FakeLogQueryPort(), code_lookup=lookup)
    analyzer.analyze(
        log_text="boom\n    at com.example.foo.Bar.baz(Bar.java:10)",
        query=LogQueryRequest(service="example-service"),
        question=None,
    )
    user_content = llm.calls[0]["messages"][1].content
    assert "## Source snippets" in user_content
    assert "src-10" in user_content


def test_analyze_skips_source_when_lookup_disabled(tmp_path: Path):
    java = tmp_path / "src/main/java/com/example/foo/Bar.java"
    java.parent.mkdir(parents=True)
    java.write_text("secret-source\n", encoding="utf-8")
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=False,
            context_lines=5,
            max_frames=5,
            max_chars=8000,
            services={"example-service": str(tmp_path)},
        )
    )
    llm = _ok_llm()
    analyzer = LogAnalyzer(llm=llm, log_query_port=FakeLogQueryPort(), code_lookup=lookup)
    analyzer.analyze(
        log_text="at com.example.foo.Bar.baz(Bar.java:1)",
        query=LogQueryRequest(service="example-service"),
        question=None,
    )
    user_content = llm.calls[0]["messages"][1].content
    assert "## Source snippets" not in user_content
    assert "secret-source" not in user_content


def test_analyze_continues_when_source_file_missing(tmp_path: Path):
    lookup = LocalJavaCodeLookup(
        CodeLookupConfig(
            enabled=True,
            context_lines=5,
            max_frames=5,
            max_chars=8000,
            services={"example-service": str(tmp_path)},
        )
    )
    llm = _ok_llm()
    analyzer = LogAnalyzer(llm=llm, log_query_port=FakeLogQueryPort(), code_lookup=lookup)
    report = analyzer.analyze(
        log_text="at com.example.foo.Missing.x(Missing.java:1)",
        query=LogQueryRequest(service="example-service"),
        question=None,
    )
    assert report.summary == "ok"
    assert report.llm_skipped is False
    user_content = llm.calls[0]["messages"][1].content
    assert "## Source snippets" not in user_content
