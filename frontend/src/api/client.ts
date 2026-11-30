import type {
  AlertRecord,
  CodeSettings,
  GrafanaSettings,
  GrafanaSettingsInput,
  GrafanaConnections,
  Labels,
  LlmSettings,
  LogQuery,
  MailItem,
  Overview,
  QueryResult,
  Report,
} from "./types";

interface RequestOptions {
  method?: "GET" | "POST" | "PUT";
  query?: Record<string, string | number | undefined>;
  body?: unknown;
  timeout?: number;
}

export class ApiError extends Error {}

export async function request<T = unknown>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const params = new URLSearchParams();
  Object.entries(options.query || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== "") params.set(key, String(value));
  });
  const url = "/api" + path + (params.size ? "?" + params.toString() : "");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeout || 30000);
  try {
    const response = await fetch(url, {
      method: options.method || "GET",
      headers:
        options.body === undefined
          ? undefined
          : { "Content-Type": "application/json" },
      body:
        options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
    });
    const raw = await response.text();
    let payload: any;
    try {
      payload = JSON.parse(raw);
    } catch {
      throw new ApiError(
        response.ok
          ? "服务返回格式异常，请检查 API 代理配置。"
          : `请求失败（HTTP ${response.status}），请检查后端服务。`,
      );
    }
    if (!response.ok) {
      const detail = payload?.detail;
      const message = Array.isArray(detail)
        ? detail
            .map(
              (item: any) =>
                `${(item.loc || []).join(".")}: ${item.msg || "参数错误"}`,
            )
            .join("；")
        : typeof detail === "string"
          ? detail
          : `请求失败（HTTP ${response.status}）`;
      throw new ApiError(message);
    }
    return payload as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      controller.signal.aborted
        ? "请求超时，请缩短查询范围或稍后重试。"
        : "无法连接后端服务，请检查服务状态。",
    );
  } finally {
    clearTimeout(timer);
  }
}

export const api = {
  health: () => request<{ status: string }>("/health", { timeout: 8000 }),
  overview: (window = "15m") =>
    request<Overview>("/projects/overview", { query: { window } }),
  labels: (project: string, start: string, end: string) =>
    request<Labels>("/projects/labels", { query: { project, start, end } }),
  logs: (body: LogQuery) =>
    request<QueryResult>("/logs/query", { method: "POST", body }),
  analyze: (
    body: Partial<LogQuery> & {
      log_text?: string;
      question?: string;
      query_loki?: boolean;
    },
  ) =>
    request<Report>("/logs/analyze", { method: "POST", body, timeout: 310000 }),
  alerts: (query: Record<string, string | number | undefined>) =>
    request<{ items: AlertRecord[] }>("/alerts", { query }),
  alert: (fingerprint: string) =>
    request<AlertRecord>("/alerts/" + encodeURIComponent(fingerprint)),
  llm: () => request<LlmSettings>("/settings/llm"),
  saveLlm: (body: {
    base_url: string;
    model: string;
    timeout_seconds: number;
    api_key?: string;
  }) => request<LlmSettings>("/settings/llm", { method: "PUT", body }),
  code: () => request<CodeSettings>("/settings/code-lookup"),
  saveCode: (body: CodeSettings) =>
    request<CodeSettings>("/settings/code-lookup", { method: "PUT", body }),
  mail: () => request<{ items: MailItem[] }>("/settings/mail"),
  grafana: () => request<GrafanaSettings>("/settings/grafana"),
  saveGrafana: (body: GrafanaSettingsInput) =>
    request<GrafanaSettings>("/settings/grafana", { method: "PUT", body }),
  testGrafana: (body: GrafanaSettingsInput) =>
    request<GrafanaConnections>("/settings/grafana/test", {
      method: "POST",
      body,
      timeout: 30000,
    }),
  saveMail: (items: MailItem[]) =>
    request<{ items: MailItem[] }>("/settings/mail", {
      method: "PUT",
      body: { items },
    }),
};
