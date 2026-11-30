import type { AlertRecord, LogQuery } from "../api/types";
import { buildQuery, type Filters } from "./logs";

export function analysisPayload(
  mode: string,
  filters: Filters,
  text: string,
  question: string,
): Partial<LogQuery> & {
  log_text?: string;
  question?: string;
  query_loki?: boolean;
} {
  const body =
    mode === "query"
      ? buildQuery(filters)
      : {
          log_text: text,
          project: filters.project || undefined,
          service: filters.service || undefined,
          query_loki: false,
        };
  return { ...body, question: question.trim() || undefined };
}

function localMinute(date: Date): string {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 16);
}

export function alertLogQuery(
  record: AlertRecord,
  fallbackProject = "",
): Record<string, string> {
  const time = Date.parse(record.handled_at);
  if (!Number.isFinite(time))
    throw new Error("告警记录时间无效，无法定位关联日志。");
  const result: Record<string, string> = {
    project: record.labels.project || fallbackProject,
    span: "custom",
    start: localMinute(new Date(time - 15 * 60_000)),
    end: localMinute(new Date(time + 5 * 60_000)),
  };
  for (const key of ["service", "host", "environment"])
    if (record.labels[key]) result[key] = record.labels[key]!;
  const severity = (
    record.labels.level ||
    record.labels.severity ||
    ""
  ).toLowerCase();
  if (severity === "error" || severity === "warn") result.severity = severity;
  return result;
}

export function reconcileSave<T>(
  current: T,
  submitted: T,
  persisted: T,
): { value: T; baseline: string } {
  return {
    value:
      JSON.stringify(current) === JSON.stringify(submitted)
        ? persisted
        : current,
    baseline: JSON.stringify(persisted),
  };
}
