import { describe, expect, it } from "vitest";
import { buildQuery, formatSelection, histogram, csvCell } from "./logs";
import type { LogLine } from "../api/types";

describe("日志查询契约", () => {
  it("必须限定项目，并保留完整查询和最多 500 条限制", () => {
    expect(() => buildQuery({ project: "" })).toThrow("选择项目");
    expect(
      buildQuery({
        project: "生产 / A",
        keyword: " ERROR ",
        severity: "error",
        limit: 500,
      }),
    ).toMatchObject({
      project: "生产 / A",
      text_contains: "ERROR",
      severity: "error",
      limit: 500,
      start: "now-15m",
      end: "now",
    });
    expect(() => buildQuery({ project: "A", limit: 501 })).toThrow("500");
  });
  it("拒绝错误或反向时间，以及后端不支持的级别", () => {
    expect(() =>
      buildQuery({ project: "A", span: "custom", start: "", end: "" }),
    ).toThrow("时间");
    expect(() =>
      buildQuery({
        project: "A",
        span: "custom",
        start: "2026-11-30T10:00",
        end: "2026-11-30T09:00",
      }),
    ).toThrow("早于");
    expect(() => buildQuery({ project: "A", severity: "info" })).toThrow(
      "级别",
    );
  });
  it("合法自定义时间转为带时区时间并省略空筛选", () => {
    const result = buildQuery({
      project: "A",
      span: "custom",
      start: "2026-11-30T09:00",
      end: "2026-11-30T10:00",
      service: "",
    });
    expect(result.start).toMatch(/Z$/);
    expect(result.service).toBeUndefined();
  });
});

describe("日志证据和可视化", () => {
  const rows: LogLine[] = [
    {
      timestamp: "2026-11-30T01:00:00Z",
      service: "gateway",
      message: "=bad\nstack frame",
      labels: { container: "web" },
    },
    {
      timestamp: "2026-11-30T01:01:00Z",
      service: "worker",
      message: "ok",
      labels: {},
    },
  ];
  it("选择后携带完整多行日志和服务，不受表格隐藏列影响", () => {
    expect(formatSelection(rows)).toContain("=bad\nstack frame");
    expect(formatSelection(rows)).toContain("gateway");
    expect(formatSelection(rows)).toContain("worker");
  });
  it("直方图只统计有效的返回行，空结果不生成虚构数据", () => {
    expect(histogram([])).toEqual([]);
    expect(histogram(rows).reduce((a, b) => a + b.count, 0)).toBe(2);
    expect(histogram([{ ...rows[0]!, timestamp: "bad" }])).toEqual([]);
  });
  it("CSV 转义引号、多行和电子表格公式前缀", () => {
    expect(csvCell("=SUM(A1)")).toBe('"\'=SUM(A1)"');
    expect(csvCell('a"b\nc')).toBe('"a""b\nc"');
  });
});
