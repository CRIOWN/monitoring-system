"""一次 Loki 查询 + 一次 LLM 分析，不做 tool_calls 循环。"""

from __future__ import annotations

import json
import logging
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from llm_client import ChatMessage, LlmClient, LlmError
from log_agent.corpus import prepare_corpus
from log_agent.prompts import DEFAULT_QUESTION, SYSTEM_PROMPT
from log_query import LogQueryError, LogQueryRequest

logger = logging.getLogger(__name__)

Confidence = Literal["low", "medium", "high"]


class AnalysisError(Exception):
    """模型返回无法解析为约定 JSON。"""


class AnalysisReport(BaseModel):
    summary: str
    suspected_cause: str
    evidence: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    confidence: Confidence = "low"
    truncated: bool = False
    queried_line_count: int = 0
    llm_skipped: bool = False


class _LlmAnalysisJson(BaseModel):
    summary: str
    suspected_cause: str
    evidence: list[str]
    recommendations: list[str]
    confidence: Confidence


class LogAnalyzer:
    def __init__(self, *, llm: LlmClient, log_query_port, code_lookup=None):
        self._llm = llm
        self._port = log_query_port
        # 默认 None：行为与第一期完全一致，不读任何源码文件
        self._code_lookup = code_lookup

    def analyze(
        self,
        log_text: Optional[str],
        query: Optional[LogQueryRequest],
        question: Optional[str],
        source_service: Optional[str] = None,
    ) -> AnalysisReport:
        chunks: list[str] = []
        queried_line_count = 0
        truncated = False

        pasted = (log_text or "").strip()
        if pasted:
            chunks.append("## Pasted logs\n" + pasted)

        if query is not None and query.has_stream_selector():
            try:
                result = self._port.query(query)
            except LogQueryError:
                raise
            queried_line_count = len(result.lines)
            truncated = truncated or result.truncated
            if result.lines:
                body = "\n".join(line.message for line in result.lines)
                chunks.append("## Queried logs\n" + body)

        raw_logs = "\n\n".join(chunks).strip()
        if not raw_logs:
            logger.info("analyze skipped llm: no log corpus queried_line_count=%s", queried_line_count)
            return AnalysisReport(
                summary="没有可用于分析的日志",
                suspected_cause="",
                evidence=[],
                recommendations=["请提供 log_text，或带 environment/service 等流选择器的查询条件"],
                confidence="low",
                truncated=False,
                queried_line_count=queried_line_count,
                llm_skipped=True,
            )

        # 源码查找失败不能阻断分析：只 warning，语料里没有片段即可。
        snippet = self._lookup_source(raw_logs, query, source_service=source_service)
        if snippet:
            chunks.append(snippet)

        raw = "\n\n".join(chunks).strip()
        corpus, corpus_truncated = prepare_corpus(raw)
        truncated = truncated or corpus_truncated
        user_question = (question or "").strip() or DEFAULT_QUESTION
        try:
            chat = self._llm.chat(
                [
                    ChatMessage(role="system", content=SYSTEM_PROMPT),
                    ChatMessage(role="user", content=f"{user_question}\n\n{corpus}"),
                ],
                json_mode=True,
            )
        except LlmError:
            raise

        parsed = _parse_llm_json(chat.content)
        return AnalysisReport(
            summary=parsed.summary,
            suspected_cause=parsed.suspected_cause,
            evidence=parsed.evidence,
            recommendations=parsed.recommendations,
            confidence=parsed.confidence,
            truncated=truncated,
            queried_line_count=queried_line_count,
            llm_skipped=False,
        )

    def _lookup_source(
        self, raw_logs: str, query: Optional[LogQueryRequest], *, source_service: Optional[str] = None
    ) -> str:
        if self._code_lookup is None:
            return ""
        service = source_service or (query.service if query is not None else None)
        try:
            return self._code_lookup.lookup(raw_logs, service) or ""
        except Exception as exc:
            logger.warning("code lookup failed service=%s err=%s", service, exc)
            return ""


def _parse_llm_json(content: str) -> _LlmAnalysisJson:
    try:
        payload = json.loads(content)
        return _LlmAnalysisJson.model_validate(payload)
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        logger.warning("llm analysis json invalid: %s", exc)
        raise AnalysisError("模型返回的 JSON 无法解析") from exc
