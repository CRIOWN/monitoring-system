"""测试不要打开仓库里的告警库，避免把样例或种子写进真实历史。"""

import pytest


@pytest.fixture(autouse=True)
def _isolate_runtime_db(tmp_path, monkeypatch):
    monkeypatch.setenv("ALERT_DB_PATH", str(tmp_path / "runtime.sqlite"))


@pytest.fixture(autouse=True)
def _local_asgi_test_transport(monkeypatch):
    # These host names exist only in Starlette's in-process transport, not in production IP checks.
    import log_agent.api.management as management
    original = management.is_loopback
    monkeypatch.setattr(management,'is_loopback',lambda host: host in ('testclient','testserver') or original(host))
    monkeypatch.delenv('MANAGEMENT_TOKEN',raising=False)
