import type { LogLine, LogQuery } from "../api/types";

export interface Filters {
  project: string;
  span?: string;
  start?: string;
  end?: string;
  environment?: string;
  service?: string;
  host?: string;
  keyword?: string;
  trace?: string;
  severity?: string;
  limit?: number;
}

export function buildQuery(filters: Filters): LogQuery {
  if (!filters.project.trim()) throw new Error("请先选择项目。");
  const limit = filters.limit ?? 100;
  if (!Number.isInteger(limit) || limit < 1 || limit > 500)
    throw new Error("日志条数必须为 1–500。");
  if (filters.severity && !["error", "warn"].includes(filters.severity))
    throw new Error("不支持此日志级别。");
  let start = `now-${filters.span || "15m"}`,
    end = "now";
  if (filters.span === "custom") {
    const from = new Date(filters.start || ""),
      to = new Date(filters.end || "");
    if (!Number.isFinite(from.getTime()) || !Number.isFinite(to.getTime()))
      throw new Error("请填写有效的开始和结束时间。");
    if (from >= to) throw new Error("开始时间必须早于结束时间。");
    start = from.toISOString();
    end = to.toISOString();
  } else if (
    !["15m", "1h", "6h", "24h", "7d"].includes(filters.span || "15m")
  ) {
    throw new Error("不支持此时间范围。");
  }
  const query: LogQuery = {
    project: filters.project.trim(),
    start,
    end,
    limit,
  };
  const values = {
    environment: filters.environment,
    service: filters.service,
    host: filters.host,
    text_contains: filters.keyword,
    trace_id: filters.trace,
    severity: filters.severity,
  };
  Object.entries(values).forEach(([key, value]) => {
    if (value?.trim()) Object.assign(query, { [key]: value.trim() });
  });
  return query;
}

export function formatSelection(lines: LogLine[]): string {
  return lines
    .map(
      (line) =>
        `[${line.timestamp}] service=${line.service || line.labels.service || "-"} host=${line.host || line.labels.host || "-"}\n${line.message}`,
    )
    .join("\n\n");
}

export function histogram(lines: LogLine[]): { time: number; count: number }[] {
  const times = lines
    .map((line) => new Date(line.timestamp).getTime())
    .filter(Number.isFinite);
  if (!times.length) return [];
  const min = Math.min(...times),
    max = Math.max(...times);
  const step = Math.max(Math.ceil((max - min + 1) / 32), 1000);
  const bins = Array.from(
    { length: Math.floor((max - min) / step) + 1 },
    (_, index) => ({ time: min + index * step, count: 0 }),
  );
  times.forEach((time) => {
    bins[Math.floor((time - min) / step)]!.count++;
  });
  return bins;
}

export function csvCell(value: unknown): string {
  let text = String(value ?? "");
  if (/^\s*[=+@-]/.test(text)) text = "'" + text;
  return '"' + text.replaceAll('"', '""') + '"';
}

export function logLevel(line: LogLine): string {
  return (
    line.level ||
    line.labels.level ||
    line.message.match(/\b(ERROR|WARN|INFO|DEBUG|TRACE|FATAL)\b/)?.[1] ||
    "LOG"
  ).toUpperCase();
}

export function dateText(value: string, compact = false): string {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value || "—";
  return new Intl.DateTimeFormat("zh-CN", {
    ...(compact ? {} : { month: "2-digit", day: "2-digit" }),
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(date);
}

export function download(
  name: string,
  content: string,
  type = "text/plain;charset=utf-8",
): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
