"""列选择落在文件里，坏文件不影响打开页面。"""

import json

from log_agent.ui.prefs import LOG_COLUMNS, load_visible_columns, save_visible_columns


def test_missing_file_shows_every_column(tmp_path):
    assert load_visible_columns(tmp_path / "missing.json") == list(LOG_COLUMNS)


def test_roundtrip_drops_unknown_and_keeps_order(tmp_path):
    path = tmp_path / "ui_prefs.json"
    saved = save_visible_columns(["日志", "不存在", "等级"], path)
    assert saved == ["等级", "日志"]
    assert load_visible_columns(path) == ["等级", "日志"]
    assert json.loads(path.read_text(encoding="utf-8"))["visible_columns"] == ["等级", "日志"]


def test_empty_selection_falls_back_to_all_columns(tmp_path):
    path = tmp_path / "ui_prefs.json"
    assert save_visible_columns([], path) == list(LOG_COLUMNS)


def test_broken_file_falls_back_to_all_columns(tmp_path):
    path = tmp_path / "ui_prefs.json"
    path.write_text("{", encoding="utf-8")
    assert load_visible_columns(path) == list(LOG_COLUMNS)
