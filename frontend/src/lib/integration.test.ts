import { describe, expect, it } from "vitest";
import { normalizeIntegration, grafanaLink } from "./integration";

describe("Grafana 接入地址", () => {
  it("校验并保留反向代理子路径，去除首尾空白和斜线", () => {
    expect(
      normalizeIntegration({
        grafana_url: " https://example.com/grafana/ ",
        loki_url: "http://localhost:3100/",
      }),
    ).toEqual({
      grafana_url: "https://example.com/grafana",
      loki_url: "http://localhost:3100",
    });
  });
  it("拒绝脚本协议、凭据与查询参数，不能生成危险的打开链接", () => {
    for (const url of [
      "javascript:alert(1)",
      "file:///tmp",
      "http://u:p@example.com",
      "https://example.com?key=x",
      "http://",
      "http://host/\x00",
      "http://[v1.host]",
    ]) {
      expect(() =>
        normalizeIntegration({
          grafana_url: url,
          loki_url: "http://localhost:3100",
        }),
      ).toThrow();
      expect(grafanaLink(url)).toBeUndefined();
    }
  });
  it("只对有效的 Grafana 地址生成打开入口", () => {
    expect(grafanaLink("http://localhost:3000/")).toBe("http://localhost:3000");
  });
});
