"""压缩日志语料：去空行、按堆栈签名抽样、再截断总长度。"""

from __future__ import annotations

import re

_HEX = re.compile(r"0x[0-9a-fA-F]+")
_DIGITS = re.compile(r"\b\d{3,}\b")


def prepare_corpus(text: str, *, max_chars: int = 24_000, max_per_signature: int = 3) -> tuple[str, bool]:
    lines = [line.rstrip() for line in (text or "").splitlines() if line.strip()]
    kept: list[str] = []
    counts: dict[str, int] = {}
    truncated = False
    for line in lines:
        signature = _signature(line)
        seen = counts.get(signature, 0)
        if seen >= max_per_signature:
            truncated = True
            continue
        counts[signature] = seen + 1
        kept.append(line)
    corpus = "\n".join(kept)
    if len(corpus) > max_chars:
        truncated = True
        corpus = corpus[:max_chars]
    return corpus, truncated


def _signature(line: str) -> str:
    # 去掉地址和长数字，让同一堆栈的重复帧归到同一签名。
    normalized = _HEX.sub("0x?", line)
    return _DIGITS.sub("#", normalized)
