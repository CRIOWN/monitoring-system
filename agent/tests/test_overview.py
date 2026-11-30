"""项目总览：标签全集合并计数，失败不记成 0。"""

import pytest

from log_query.models import LogQueryError
from log_query.overview import build_project_overview


class FakePort:
    def __init__(self, projects, errors=None, warns=None, fail=None):
        self.projects = projects
        self.errors = errors or {}
        self.warns = warns or {}
        self.fail = fail
        self.queries = []

    def label_values(self, name):
        if self.fail == "labels":
            raise LogQueryError("labels down")
        assert name == "project"
        return list(self.projects)

    def instant_query(self, logql):
        self.queries.append(logql)
        if self.fail == "count":
            raise LogQueryError("count down")
        source = self.errors if " ERROR " in logql else self.warns
        return [{"metric": {"project": name}, "value": value} for name, value in source.items()]


def test_overview_keeps_zero_projects_and_sorts_errors_first():
    port = FakePort(
        ["monitoring-system", "example-app", "quiet"],
        errors={"example-app": 2},
        warns={"example-app": 4, "monitoring-system": 40},
    )
    result = build_project_overview(port, "15m")
    assert [item.project for item in result.items] == ["example-app", "monitoring-system", "quiet"]
    assert result.items[0].error_count == 2
    assert result.items[1].warn_count == 40
    assert result.items[2].error_count == 0
    assert result.items[2].warn_count == 0
    assert any(" ERROR " in query and "[15m]" in query for query in port.queries)
    assert any(" WARN " in query and "[15m]" in query for query in port.queries)


def test_overview_count_failure_is_not_zero():
    port = FakePort(["example-app"], fail="count")
    with pytest.raises(LogQueryError):
        build_project_overview(port, "1h")
