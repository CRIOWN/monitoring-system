export interface LogLine {
  timestamp: string;
  service?: string | null;
  host?: string | null;
  environment?: string | null;
  message: string;
  trace_id?: string | null;
  level?: string | null;
  thread?: string | null;
  logger?: string | null;
  labels: Record<string, string>;
}
export interface LogQuery {
  project: string;
  start: string;
  end: string;
  limit: number;
  environment?: string;
  service?: string;
  host?: string;
  container?: string;
  text_contains?: string;
  trace_id?: string;
  severity?: string;
}
export interface QueryResult {
  lines: LogLine[];
  truncated: boolean;
}
export interface Project {
  project: string;
  error_count: number;
  warn_count: number;
}
export interface Overview {
  window: string;
  items: Project[];
}
export interface Labels {
  project: string;
  window: string;
  environments: string[];
  services: string[];
  hosts: string[];
}
export interface Report {
  summary: string;
  suspected_cause: string;
  evidence: string[];
  recommendations: string[];
  confidence: "low" | "medium" | "high";
  truncated: boolean;
  queried_line_count: number;
  llm_skipped: boolean;
}
export interface AlertRecord {
  fingerprint: string;
  skipped: string | null;
  labels: Record<string, string>;
  title: string;
  report: Report | null;
  handled_at: string;
}
export interface LlmSettings {
  base_url: string;
  model: string;
  timeout_seconds: number;
  api_key_set: boolean;
  source: string;
}
export interface CodeRoot {
  service: string;
  root_path: string;
}
export interface CodeSettings {
  enabled: boolean;
  roots: CodeRoot[];
}
export interface MailItem {
  project: string;
  address: string;
}
export interface GrafanaSettingsInput {
  grafana_url: string;
  loki_url: string;
}
export interface GrafanaSettings extends GrafanaSettingsInput {
  source: "database" | "environment" | "default";
}
export interface ConnectionResult {
  ok: boolean;
  message: string;
}
export interface GrafanaConnections {
  grafana: ConnectionResult;
  loki: ConnectionResult;
}
