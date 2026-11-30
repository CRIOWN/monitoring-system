"""测试不要打开仓库里的告警库，避免把样例或种子写进真实历史。"""

import pytest


@pytest.fixture(autouse=True)
def _isolate_runtime_db(tmp_path, monkeypatch):
    monkeypatch.setenv("ALERT_DB_PATH", str(tmp_path / "runtime.sqlite"))
