<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { api } from "../api/client";
import type { LogLine, LogQuery, QueryResult } from "../api/types";
import {
  buildQuery,
  csvCell,
  dateText,
  download,
  formatSelection,
  histogram,
  logLevel,
  type Filters,
} from "../lib/logs";
import { workspace, analysisDraft } from "../state";
import AppIcon from "../components/AppIcon.vue";
import QueryFilters from "../components/QueryFilters.vue";
import FeedbackState from "../components/FeedbackState.vue";
const route = useRoute(),
  router = useRouter();
const filters = ref<Filters>({
  project: "",
  span: "15m",
  severity: "",
  limit: 100,
});
const result = ref<QueryResult | null>(null),
  submitted = ref<LogQuery | null>(null),
  loading = ref(false),
  error = ref(""),
  duration = ref(0);
const selected = ref<LogLine[]>([]),
  detail = ref<LogLine | null>(null),
  wrap = ref(false),
  format = ref("text");
const columns = [
  { key: "timestamp", label: "时间" },
  { key: "level", label: "级别" },
  { key: "service", label: "服务" },
  { key: "environment", label: "环境" },
  { key: "host", label: "主机" },
  { key: "container", label: "容器" },
  { key: "thread", label: "线程" },
  { key: "logger", label: "Logger" },
  { key: "trace_id", label: "Trace ID" },
  { key: "message", label: "日志内容" },
];
const defaultColumns = ["timestamp", "level", "service", "message"];
function initialColumns(): string[] {
  try {
    const value = JSON.parse(
      localStorage.getItem("monitoring.logColumns") || "null",
    );
    const valid = Array.isArray(value)
      ? value.filter((key) => columns.some((c) => c.key === key))
      : [];
    return valid.length ? valid : defaultColumns;
  } catch {
    return defaultColumns;
  }
}
const visible = ref<string[]>(initialColumns());
watch(
  visible,
  (value) => {
    if (!value.length) {
      visible.value = [...defaultColumns];
      return;
    }
    try {
      localStorage.setItem("monitoring.logColumns", JSON.stringify(value));
    } catch {
      /* 浏览器存储不可用时保留内存偏好 */
    }
  },
  { deep: true },
);
const bins = computed(() => histogram(result.value?.lines || []));
const maxBin = computed(() =>
  Math.max(1, ...bins.value.map((bin) => bin.count)),
);
const counts = computed(() =>
  (result.value?.lines || []).reduce(
    (acc, line) => {
      const level = logLevel(line);
      if (level === "ERROR") acc.error++;
      if (level === "WARN") acc.warn++;
      return acc;
    },
    { error: 0, warn: 0 },
  ),
);
let sequence = 0;
onUnmounted(() => {
  sequence++;
});
function readRoute() {
  sequence++;
  loading.value = false;
  const q = route.query;
  const project = String(q.project || "");
  if (filters.value.project !== project) {
    result.value = null;
    submitted.value = null;
    selected.value = [];
    detail.value = null;
  }
  filters.value = {
    project,
    span: String(q.span || "15m"),
    start: String(q.start || ""),
    end: String(q.end || ""),
    environment: String(q.environment || ""),
    service: String(q.service || ""),
    host: String(q.host || ""),
    severity: String(q.severity || ""),
    keyword: String(q.keyword || ""),
    trace: String(q.trace || ""),
    limit: q.limit ? Number(q.limit) : 100,
  };
  if (project) void run(false);
}
watch(() => route.query, readRoute, { immediate: true });
watch(
  () => workspace.overview,
  (value) => {
    if (!route.query.project && value?.items.length)
      void router.replace({
        query: { ...route.query, project: value.items[0]!.project },
      });
  },
  { immediate: true },
);
watch(
  () => workspace.refreshKey,
  () => {
    if (filters.value.project) void run(false);
  },
);
async function run(updateUrl = true) {
  let query: LogQuery;
  try {
    query = buildQuery(filters.value);
  } catch (err) {
    error.value = (err as Error).message;
    return;
  }
  if (updateUrl) {
    const next: Record<string, string> = {
      project: filters.value.project,
      span: filters.value.span || "15m",
      limit: String(filters.value.limit || 100),
    };
    for (const key of [
      "environment",
      "service",
      "host",
      "severity",
      "keyword",
      "trace",
    ] as const)
      if (filters.value[key]) next[key] = filters.value[key]!;
    if (filters.value.span === "custom") {
      next.start = filters.value.start || "";
      next.end = filters.value.end || "";
    }
    const same =
      Object.keys(next).length === Object.keys(route.query).length &&
      Object.entries(next).every(([key, value]) => route.query[key] === value);
    if (!same) {
      await router.replace({ query: next });
      return;
    }
  }
  const ticket = ++sequence,
    began = performance.now();
  loading.value = true;
  error.value = "";
  selected.value = [];
  try {
    const response = await api.logs(query);
    if (ticket !== sequence) return;
    result.value = response;
    submitted.value = query;
    duration.value = Math.round(performance.now() - began);
  } catch (err) {
    if (ticket === sequence) error.value = (err as Error).message;
  } finally {
    if (ticket === sequence) loading.value = false;
  }
}
function sendToAnalysis(lines: LogLine[]) {
  if (!lines.length || !submitted.value) return;
  analysisDraft.value = {
    project: submitted.value.project,
    text: formatSelection(lines),
  };
  void router.push({
    path: "/analysis",
    query: {
      project: submitted.value.project,
      service: submitted.value.service || undefined,
    },
  });
}
async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success("已复制");
  } catch {
    ElMessage.error("无法访问剪贴板，请手动选中复制。");
  }
}
function exportLogs() {
  const lines = result.value?.lines || [];
  const rows = [
    ["时间", "级别", "服务", "环境", "主机", "日志"],
    ...lines.map((line) => [
      line.timestamp,
      logLevel(line),
      line.service,
      line.environment,
      line.host,
      line.message,
    ]),
  ];
  download(
    `logs-${submitted.value?.project || "export"}.csv`,
    "\uFEFF" + rows.map((row) => row.map(csvCell).join(",")).join("\r\n"),
    "text/csv;charset=utf-8",
  );
}
function parts(message: string) {
  const needle = submitted.value?.text_contains || "";
  if (!needle) return [{ text: message, match: false }];
  const result: { text: string; match: boolean }[] = [];
  let index = 0,
    next = message.indexOf(needle);
  while (next !== -1) {
    result.push(
      { text: message.slice(index, next), match: false },
      { text: needle, match: true },
    );
    index = next + needle.length;
    next = message.indexOf(needle, index);
  }
  result.push({ text: message.slice(index), match: false });
  return result;
}
function pretty(line: LogLine): string {
  try {
    return JSON.stringify(JSON.parse(line.message), null, 2);
  } catch {
    return line.message;
  }
}
function openRow(row: LogLine, column: { type: string }) {
  if (column.type !== "selection") {
    detail.value = row;
    format.value = "text";
  }
}
</script>
<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">LOG EXPLORER</div>
      <h1>日志检索</h1>
      <p>从海量信息中找到关键线索，保留每一条完整证据。</p>
    </div>
    <span class="context-chip"
      ><AppIcon name="folder" :size="15" />{{
        filters.project || "请在顶部选择项目"
      }}</span
    >
  </div>
  <section class="panel">
    <QueryFilters v-model="filters" :loading="loading" @submit="run()" />
  </section>
  <el-alert
    v-if="error"
    class="page-alert"
    type="error"
    :title="error"
    :description="result ? '下方保留上次查询结果，尚未更新。' : undefined"
    show-icon
    :closable="false"
  />
  <section
    class="panel log-results"
    :class="{ 'data-stale': !!error && !!result }"
  >
    <div class="panel-heading">
      <div class="results-title">
        <h2>
          查询结果
          <span class="count-label">{{
            result ? result.lines.length : "—"
          }}</span>
        </h2>
        <span v-if="result" class="quiet-text"
          >耗时 {{ duration }} ms<span v-if="submitted">
            · {{ submitted.project }}</span
          ></span
        >
      </div>
      <div class="table-tools">
        <el-checkbox v-model="wrap">自动换行</el-checkbox
        ><el-popover placement="bottom-end" :width="240" trigger="click"
          ><template #reference
            ><el-button size="small"
              ><AppIcon name="view" :size="14" />显示列</el-button
            ></template
          >
          <div class="column-picker">
            <strong>日志显示列</strong
            ><el-checkbox-group v-model="visible"
              ><el-checkbox
                v-for="column in columns"
                :key="column.key"
                :label="column.key"
                >{{ column.label }}</el-checkbox
              ></el-checkbox-group
            >
          </div></el-popover
        ><el-button
          size="small"
          :disabled="!result?.lines.length"
          @click="exportLogs"
          ><AppIcon name="download" :size="14" />导出 CSV</el-button
        >
      </div>
    </div>
    <div v-if="bins.length" class="histogram">
      <div class="histogram-caption">
        <span><i class="legend-blue"></i>返回日志的时间分布</span
        ><span>仅当前 {{ result?.lines.length }} 条结果</span>
      </div>
      <div class="histogram-bars">
        <div
          v-for="bin in bins"
          :key="bin.time"
          class="histogram-bin"
          :title="`${dateText(new Date(bin.time).toISOString())} · ${bin.count} 条`"
        >
          <i :style="{ height: `${(bin.count / maxBin) * 100}%` }"></i>
        </div>
      </div>
      <div class="histogram-axis">
        <span>{{ dateText(new Date(bins[0]!.time).toISOString(), true) }}</span
        ><span>{{
          dateText(new Date(bins[bins.length - 1]!.time).toISOString(), true)
        }}</span>
      </div>
    </div>
    <div v-if="selected.length" class="selection-bar">
      <span
        ><AppIcon name="select" :size="16" />已选中
        <strong>{{ selected.length }}</strong> 条日志</span
      ><el-button type="primary" size="small" @click="sendToAnalysis(selected)"
        ><AppIcon name="analysis" :size="15" />交给 AI 分析<AppIcon
          name="right"
          :size="12"
      /></el-button>
    </div>
    <div v-if="loading && !result" class="skeleton-pad">
      <el-skeleton :rows="7" animated />
    </div>
    <FeedbackState
      v-else-if="!filters.project"
      title="先选择一个项目"
      description="通过页面右上方项目选择器，进入对应项目的日志工作区。"
    />
    <FeedbackState
      v-else-if="!result && error"
      title="日志查询失败"
      :description="error"
      error
      @retry="run()"
    />
    <FeedbackState
      v-else-if="!result"
      title="从一次查询开始"
      description="设置时间范围与筛选条件，点击「查询日志」查看结果。"
    />
    <FeedbackState
      v-else-if="!result.lines.length"
      title="没有匹配的日志"
      description="试试扩大时间范围，或减少关键字、级别等筛选条件。"
    />
    <el-table
      v-else
      :data="result.lines"
      :max-height="560"
      class="log-table"
      :class="{ 'wrap-lines': wrap }"
      @selection-change="(rows: LogLine[]) => (selected = rows)"
      @row-click="openRow"
      ><el-table-column type="selection" width="46" fixed /><el-table-column
        v-if="visible.includes('timestamp')"
        label="时间"
        width="158"
        ><template #default="{ row }"
          ><span class="mono timestamp">{{
            dateText(row.timestamp)
          }}</span></template
        ></el-table-column
      ><el-table-column v-if="visible.includes('level')" label="级别" width="90"
        ><template #default="{ row }"
          ><span
            class="level-tag"
            :class="'level-' + logLevel(row).toLowerCase()"
            >{{ logLevel(row) }}</span
          ></template
        ></el-table-column
      ><el-table-column
        v-if="visible.includes('service')"
        prop="service"
        label="服务"
        min-width="150"
        show-overflow-tooltip /><el-table-column
        v-for="column in columns.filter(
          (c) =>
            visible.includes(c.key) &&
            !['timestamp', 'level', 'service', 'message'].includes(c.key),
        )"
        :key="column.key"
        :label="column.label"
        min-width="150"
        show-overflow-tooltip
        ><template #default="{ row }">{{
          row[column.key] || row.labels[column.key] || "—"
        }}</template></el-table-column
      ><el-table-column
        v-if="visible.includes('message')"
        label="日志内容"
        min-width="460"
        ><template #default="{ row }"
          ><span class="log-message"
            ><template v-for="(part, index) in parts(row.message)" :key="index"
              ><mark v-if="part.match">{{ part.text }}</mark
              ><template v-else>{{ part.text }}</template></template
            ></span
          ></template
        ></el-table-column
      ><el-table-column width="46" fixed="right"
        ><template #default="{ row }"
          ><button
            class="icon-button small"
            aria-label="查看日志详情"
            @click.stop="
              detail = row;
              format = 'text';
            "
          >
            <AppIcon
              name="right"
              :size="14"
            /></button></template></el-table-column
    ></el-table>
    <div v-if="result" class="log-result-foot">
      <div>
        <span class="status-dot dot-blue"></span>返回
        {{ result.lines.length }} 条<span class="foot-divider">|</span
        ><span class="error-number">{{ counts.error }} ERROR</span
        ><span>{{ counts.warn }} WARN</span>
      </div>
      <span>{{
        result.truncated
          ? "结果已截断，请缩小范围或增加返回条数（最多 500）"
          : "已返回本次查询结果"
      }}</span>
    </div>
  </section>
  <el-drawer
    :model-value="!!detail"
    title="日志详情"
    size="min(680px, 94vw)"
    @close="detail = null"
    ><template v-if="detail"
      ><div class="detail-top">
        <span
          class="level-tag"
          :class="'level-' + logLevel(detail).toLowerCase()"
          >{{ logLevel(detail) }}</span
        ><span class="mono quiet-text">{{ dateText(detail.timestamp) }}</span>
      </div>
      <div class="detail-metadata">
        <div
          v-for="field in [
            { label: '服务', value: detail.service },
            { label: '环境', value: detail.environment },
            { label: '主机', value: detail.host },
            { label: 'Trace ID', value: detail.trace_id },
            { label: '线程', value: detail.thread },
            { label: 'Logger', value: detail.logger },
          ]"
          :key="field.label"
        >
          <span>{{ field.label }}</span
          ><strong>{{ field.value || "—" }}</strong>
        </div>
      </div>
      <div class="detail-section-heading">
        <h3>原始日志</h3>
        <div class="inline-actions">
          <el-radio-group v-model="format" size="small"
            ><el-radio-button value="text">原文</el-radio-button
            ><el-radio-button value="json"
              >格式化</el-radio-button
            ></el-radio-group
          ><el-button size="small" @click="copy(detail.message)"
            ><AppIcon name="copy" :size="14" />复制</el-button
          >
        </div>
      </div>
      <pre class="code-block">{{
        format === "json" ? pretty(detail) : detail.message
      }}</pre>
      <h3 class="detail-section-title">日志标签</h3>
      <div class="label-list">
        <div v-for="(value, key) in detail.labels" :key="key">
          <code>{{ key }}</code
          ><span>{{ value }}</span>
        </div>
      </div>
      <div class="drawer-actions">
        <el-button type="primary" @click="sendToAnalysis([detail])"
          ><AppIcon name="analysis" />分析这条日志</el-button
        ><el-button @click="detail = null">关闭</el-button>
      </div></template
    ></el-drawer
  >
</template>
