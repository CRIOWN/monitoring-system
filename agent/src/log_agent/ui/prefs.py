"""日志表要显示哪些列。写在本机文件里，刷新页面后还在。"""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# 顺序就是表格从左到右的列序。日志放最后，并给足宽度，方便往右滑着看。
LOG_COLUMNS = (
    "时间",
    "等级",
    "服务",
    "环境",
    "主机",
    "容器",
    "线程",
    "logger",
    "trace",
    "日志",
)

# 像素宽度加起来超过页面，表格才会出现内部横向滚动，而不是把日志列挤扁。
COLUMN_WIDTHS = {
    "时间": 190,
    "等级": 88,
    "服务": 180,
    "环境": 100,
    "主机": 160,
    "容器": 150,
    "线程": 160,
    "logger": 260,
    "trace": 220,
    "日志": 1400,
}


def default_prefs_path() -> Path:
    """和告警库一样放在仓库 data 目录，该目录已被 gitignore。"""
    root = Path(__file__).resolve().parents[4]
    return root / "data" / "ui_prefs.json"


def normalize_visible_columns(raw) -> list[str]:
    """丢掉不认识的列，并按固定顺序排。空选择表示调用方要自己决定怎么兜底。"""
    if not isinstance(raw, list):
        return []
    selected = {str(name) for name in raw}
    return [name for name in LOG_COLUMNS if name in selected]


def load_visible_columns(path: Path | None = None) -> list[str]:
    """没有文件或文件坏了时显示全部列，避免刷新后表格空白。"""
    path = default_prefs_path() if path is None else path
    if not path.is_file():
        return list(LOG_COLUMNS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("ui prefs unreadable path=%s err=%s", path, exc)
        return list(LOG_COLUMNS)
    if not isinstance(data, dict):
        return list(LOG_COLUMNS)
    chosen = normalize_visible_columns(data.get("visible_columns"))
    return chosen or list(LOG_COLUMNS)


def save_visible_columns(columns, path: Path | None = None) -> list[str]:
    """内容和文件一致时不重写。返回实际保存的列。"""
    path = default_prefs_path() if path is None else path
    chosen = normalize_visible_columns(columns)
    if not chosen:
        chosen = list(LOG_COLUMNS)
    if path.is_file() and load_visible_columns(path) == chosen:
        return chosen
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"visible_columns": chosen}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return chosen
