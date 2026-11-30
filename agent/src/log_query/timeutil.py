"""把 now / RFC3339 转成 Loki 查询用的 Unix 纳秒时间戳。"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone

from log_query.models import LogQueryError

_RELATIVE = re.compile(r"^now(?:-(\d+)([smhd]))?$")


def parse_time_to_ns(value: str, *, now: float | None = None) -> int:
    """支持 now、now-15m，以及 RFC3339（可带 Z）。"""
    raw = (value or "").strip()
    if not raw:
        raise LogQueryError("time value must not be empty")
    clock = time.time() if now is None else now
    relative = _RELATIVE.match(raw)
    if relative:
        amount, unit = relative.group(1), relative.group(2)
        seconds = 0
        if amount and unit:
            multipliers = {"s": 1, "m": 60, "h": 3600, "d": 86400}
            seconds = int(amount) * multipliers[unit]
        return int((clock - seconds) * 1_000_000_000)

    iso = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError as exc:
        raise LogQueryError(f"unsupported time format: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1_000_000_000)
