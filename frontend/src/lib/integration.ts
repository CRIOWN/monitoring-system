import type { GrafanaSettingsInput } from "../api/types";

function normalize(value: string, name: string): string {
  const text = value.trim().replace(/\/+$/, "");
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    throw new Error(`请填写有效的 ${name} 地址。`);
  }
  if (
    !["http:", "https:"].includes(url.protocol) ||
    !url.hostname ||
    url.username ||
    url.password ||
    /[?#\s\\]/.test(text) ||
    [...text].some(
      (char) => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127,
    ) ||
    url.port === "0"
  ) {
    throw new Error(
      `${name} 须为 HTTP(S) 地址，不含账号、密码、查询参数或片段。`,
    );
  }
  return text;
}

export function normalizeIntegration(
  value: GrafanaSettingsInput,
): GrafanaSettingsInput {
  return {
    grafana_url: normalize(value.grafana_url, "Grafana"),
    loki_url: normalize(value.loki_url, "Loki"),
  };
}
export function grafanaLink(value: string): string | undefined {
  try {
    return normalize(value, "Grafana");
  } catch {
    return undefined;
  }
}
