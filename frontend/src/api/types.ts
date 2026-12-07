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
  classification?: 'business' | 'defect' | 'infrastructure' | 'unknown';
  classification_reason?: string;
  repair_recommended?: boolean;
}
export interface AlertRecord {
  fingerprint: string;
  skipped: string | null;
  labels: Record<string, string>;
  title: string;
  report: Report | null;
  handled_at: string;
  repair_task?: RepairTask | null;
}

export interface RepairProject {
  project: string;
  enabled: boolean;
  repository: string;
  base_branch: string;
  credential_id: string;
  agent_id: string;
  services: string[];
  test_commands: string[][];
  allowed_paths: string[];
  business_rules: string[];
  commit_name: string;
  commit_email: string;
  timeout_seconds: number;
  max_changed_files: number;
}
export interface RepairTask {
  id: string;
  project: string;
  fingerprint: string;
  title: string;
  service: string;
  status: string;
  created_at: number;
  updated_at: number;
  base_sha: string;
  commit_sha: string;
  branch: string;
  branch_url: string;
  repository: string;
  base_branch: string;
  files: string[];
  test_results: { command: string[]; exit_code: number; output: string }[];
  error: string;
  parent_id: string;
  report: Report;
  agent_output?: string;
  agent_snapshot?: Partial<LocalAgent>;
  commit_message?: string;
}
export interface GitCredential { id: string; name: string; username: string; repository: string; created_at: number; configured: boolean; projects?: string[] }
export interface AgentProfile {
  id: string; name: string; kind: 'codex' | 'cursor' | 'zcode' | 'claude' | 'opencode' | 'custom';
  program: string; model: string; args: string[]; enabled: boolean;
}
export interface LocalAgent extends AgentProfile { version?: string; status?: string; checked_at?: number; last_error?: string; is_default?: boolean; revision: string }
export interface RepairWorkerState { online: boolean; heartbeat_at: number | null }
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
