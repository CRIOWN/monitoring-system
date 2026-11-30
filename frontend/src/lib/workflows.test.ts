import { describe, expect, it } from "vitest";
import { analysisPayload, alertLogQuery, reconcileSave } from "./workflows";
import type { AlertRecord } from "../api/types";

describe("分析和历史日志范围", () => {
  it("选中日志仅分析传入证据，项目元数据不会触发额外 Loki 查询", () => {
    expect(
      analysisPayload(
        "paste",
        { project: "A", service: "gateway" },
        "old stack",
        "why",
      ),
    ).toMatchObject({
      log_text: "old stack",
      project: "A",
      service: "gateway",
      query_loki: false,
      question: "why",
    });
    expect(
      analysisPayload("query", { project: "A", span: "1h" }, "", ""),
    ).toMatchObject({ project: "A", start: "now-1h" });
  });
  it("历史告警跳转围绕记录时间查询，并保留 WARN 筛选与标签", () => {
    const item: AlertRecord = {
      fingerprint: "old",
      title: "warn",
      report: null,
      skipped: null,
      handled_at: "2026-10-25T10:00:00Z",
      labels: {
        project: "A",
        service: "gateway",
        host: "h1",
        environment: "prod",
        severity: "warn",
      },
    };
    const query = alertLogQuery(item);
    expect(query).toMatchObject({
      project: "A",
      service: "gateway",
      host: "h1",
      environment: "prod",
      span: "custom",
      severity: "warn",
    });
    expect(new Date(query.start!).getTime()).toBe(
      Date.parse(item.handled_at) - 15 * 60_000,
    );
    expect(new Date(query.end!).getTime()).toBe(
      Date.parse(item.handled_at) + 5 * 60_000,
    );
    expect(() => alertLogQuery({ ...item, handled_at: "bad" })).toThrow("时间");
    expect(
      alertLogQuery({ ...item, labels: { project: "A" } }).severity,
    ).toBeUndefined();
  });
});

describe("保存期间的后续编辑", () => {
  it("返回后保留用户刚输入的新模型，基线仍为后端实际保存值", () => {
    const submitted = { model: "A", api_key: "" },
      current = { model: "B", api_key: "new" };
    const result = reconcileSave(current, submitted, submitted);
    expect(result.value).toEqual(current);
    expect(result.baseline).toBe(JSON.stringify(submitted));
    expect(JSON.stringify(result.value)).not.toBe(result.baseline);
  });
  it("源码或邮箱新增行不被保存响应覆盖，未继续编辑时采用规范化结果", () => {
    const submitted = [{ project: " A ", address: "a@example.com" }];
    const persisted = [{ project: "A", address: "a@example.com" }];
    const current = [...submitted, { project: "B", address: "b@example.com" }];
    expect(reconcileSave(current, submitted, persisted).value).toEqual(current);
    expect(reconcileSave(submitted, submitted, persisted).value).toEqual(
      persisted,
    );
  });
});
