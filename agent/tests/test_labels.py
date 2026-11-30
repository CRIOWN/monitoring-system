"""按项目取环境、服务、主机。Loki 失败不能变成空列表。"""

import pytest
from fastapi.testclient import TestClient

from log_agent.api.app import create_app
from log_query.models import LogQueryError
from log_query.timeutil import parse_time_to_ns


class LabelPort:
    def __init__(self, values=None, fail_on=None):
        self.values = values or {}
        self.fail_on = fail_on
        self.calls = []

    def label_values(self, name, *, query=None, start=None, end=None):
        self.calls.append((name, query, start, end))
        if name == self.fail_on:
            raise LogQueryError("loki label values failed")
        return list(self.values.get(name, []))


def test_project_labels_scopes_query_and_sorts(monkeypatch):
    monkeypatch.setattr("log_query.timeutil.time.time", lambda: 1_700_000_000.0)
    from log_query.labels import build_project_labels

    port = LabelPort(
        {
            "environment": ["test", "prod"],
            "service": ["b", "a"],
            "host": [],
        }
    )
    result = build_project_labels(port, 'Beam"s', "15m")
    assert result.project == 'Beam"s'
    assert result.window == "15m"
    assert result.environments == ["prod", "test"]
    assert result.services == ["a", "b"]
    assert result.hosts == []
    assert [call[0] for call in port.calls] == ["environment", "service", "host"]
    query, start, end = port.calls[0][1:]
    assert query == '{project="Beam\\"s"}'
    assert start == str(parse_time_to_ns("now-15m"))
    assert end == str(parse_time_to_ns("now"))


def test_project_labels_failure_is_not_an_empty_catalog():
    from log_query.labels import build_project_labels

    port = LabelPort({"environment": ["prod"]}, fail_on="service")
    with pytest.raises(LogQueryError):
        build_project_labels(port, "example-app", "1h")


def test_labels_api_rejects_blank_project_and_bad_window():
    client = TestClient(create_app(log_query_port=LabelPort()))
    missing = client.get("/api/projects/labels", params={"window": "15m"})
    bad_window = client.get("/api/projects/labels", params={"project": "example-app", "window": "2h"})
    assert missing.status_code == 400
    assert bad_window.status_code == 400


def test_labels_api_loki_failure_is_502():
    client = TestClient(create_app(log_query_port=LabelPort(fail_on="host")))
    response = client.get("/api/projects/labels", params={"project": "example-app", "window": "15m"})
    assert response.status_code == 502
    assert response.json().get("environments") is None
