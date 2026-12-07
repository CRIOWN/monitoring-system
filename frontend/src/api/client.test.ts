import { afterEach, describe, expect, it, vi } from "vitest";
import { request } from "./client";

afterEach(() => vi.unstubAllGlobals());

describe("HTTP 客户端", () => {
  it("通过同源 API 请求并正确编码项目名", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValue(new Response('{"items":[]}', { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    await expect(
      request("/projects/labels", {
        query: { project: "生产 / A", empty: "" },
      }),
    ).resolves.toEqual({ items: [] });
    expect(fetcher.mock.calls[0]![0]).toBe(
      "/api/projects/labels?project=%E7%94%9F%E4%BA%A7+%2F+A",
    );
  });
  it("保留 FastAPI 的字段校验信息，不把 422 当空数据", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            JSON.stringify({
              detail: [
                {
                  loc: ["body", "limit"],
                  msg: "Input should be less than or equal to 500",
                },
              ],
            }),
            { status: 422 },
          ),
        ),
    );
    await expect(request("/logs/query")).rejects.toThrow("limit");
  });
  it("网关返回非 JSON 错误时提供可读信息", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response("<html>upstream failed</html>", { status: 502 }),
        ),
    );
    await expect(request("/health")).rejects.toThrow("502");
  });
  it("网络错误显示连接失败", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );
    await expect(request("/health")).rejects.toThrow("连接");
  });
});
// Credential deletion returns no JSON body.
it('accepts a successful empty DELETE response', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
  await expect(request('/settings/git-credentials/test', { method: 'DELETE' })).resolves.toBeUndefined();
});
