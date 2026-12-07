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
  RepairProject, RepairTask, RepairWorkerState, GitCredential, AgentProfile, LocalAgent,
} from "./types";
import { managementToken } from './management';

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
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
    const headers: Record<string, string> = {};
    if (options.body !== undefined) headers['Content-Type'] = 'application/json';
    const token = managementToken();
    if (token) headers['X-Management-Token'] = token;
    const response = await fetch(url, {
      method: options.method || "GET",
      headers: Object.keys(headers).length ? headers : undefined,
      body:
        options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
    });
    if (response.status === 204 && response.ok) return undefined as T;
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
  managementStatus: () => request<{ token_required: boolean }>('/management/status'),
  credentials: () => request<{ items: GitCredential[] }>('/settings/git-credentials'),
  createCredential: (body: { name: string; username: string; password: string; repository: string }) => request<GitCredential>('/settings/git-credentials', { method: 'POST', body }),
  deleteCredential: (id: string) => request<void>('/settings/git-credentials/' + encodeURIComponent(id), { method: 'DELETE' }),
  localAgents: () => request<{ items: LocalAgent[]; default_id: string }>('/settings/local-agents'),
  saveAgent: (body: AgentProfile) => request<LocalAgent>('/settings/local-agents', { method: 'POST', body }),
  discoverAgents: () => request<{ items: LocalAgent[] }>('/settings/local-agents/discover', { method: 'POST' }),
  agentAction: (id: string, action: 'check' | 'smoke' | 'default') => request<LocalAgent>('/settings/local-agents/' + encodeURIComponent(id) + '/' + action, { method: 'POST', timeout: action === 'smoke' ? 140000 : 30000 }),
  deleteAgent: (id: string) => request<void>('/settings/local-agents/' + encodeURIComponent(id), { method: 'DELETE' }),
  repairProjects: () => request<{ items: RepairProject[]; worker: RepairWorkerState }>('/settings/repairs'),
  saveRepairProject: (body: RepairProject) => request<RepairProject>('/settings/repairs', { method: 'PUT', body }),
  checkRepairProject: (body: RepairProject) => request<{ ok: boolean; message: string; base_sha: string }>('/settings/repairs/check', { method: 'POST', body, timeout: 15000 }),
  repairs: (query: Record<string, string | undefined>) => request<{ items: RepairTask[]; worker: RepairWorkerState }>('/repairs', { query }),
  repair: (id: string) => request<RepairTask>('/repairs/' + encodeURIComponent(id)),
  repairAction: (id: string, action: 'retry' | 'cancel') => request<RepairTask>('/repairs/' + encodeURIComponent(id) + '/' + action, { method: 'POST' }),
  reanalyzeAlert: (fingerprint: string) => request('/alerts/' + encodeURIComponent(fingerprint) + '/reanalyze', { method: 'POST', timeout: 310000 }),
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
