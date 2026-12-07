<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { api } from "../api/client";
import type { AlertRecord } from "../api/types";
import { dateText } from "../lib/logs";
import { alertLogQuery } from "../lib/workflows";
import { workspace } from "../state";
import AppIcon from "../components/AppIcon.vue";
import ReportPanel from "../components/ReportPanel.vue";
import FeedbackState from "../components/FeedbackState.vue";
import { classificationLabel, repairLabel } from '../lib/repairs';
const reanalyzing = ref(false);
const route = useRoute(),
  router = useRouter();
const records = ref<AlertRecord[]>([]),
  loading = ref(false),
  error = ref(""),
  searched = ref(false),
  keyword = ref(""),
  span = ref("7d"),
  start = ref(""),
  end = ref(""),
  detail = ref<AlertRecord | null>(null);
const project = computed(() => String(route.query.project || ""));
const reported = computed(
  () =>
    records.value.filter((item) => item.report && !item.report.llm_skipped)
      .length,
);
let sequence = 0;
onUnmounted(() => {
  sequence++;
});
function status(record: AlertRecord) {
  if (record.skipped)
    return (
      (
        {
          resolved: "已恢复通知",
          cooldown: "冷却期跳过",
          no_logs: "无日志证据",
          not_firing: "非触发通知",
          duplicate: "重复通知",
        } as Record<string, string>
      )[record.skipped] || "已跳过分析"
    );
  return record.report?.llm_skipped
    ? "无日志证据"
    : record.report
      ? "分析完成"
      : "已记录";
}
async function load() {
  const ticket = ++sequence;
  let from: string | undefined, to: string | undefined;
  if (span.value === "custom") {
    const left = new Date(start.value),
      right = new Date(end.value);
    if (
      !Number.isFinite(left.getTime()) ||
      !Number.isFinite(right.getTime()) ||
      left >= right
    ) {
      error.value = "请填写有效时间，开始时间必须早于结束时间。";
      return;
    }
    from = left.toISOString();
    to = right.toISOString();
  } else if (span.value !== "all") {
    from = "now-" + span.value;
    to = "now";
  }
  loading.value = true;
  error.value = "";
  try {
    const response = await api.alerts({
      project: project.value,
      start: from,
      end: to,
      keyword: keyword.value.trim(),
      limit: 200,
    });
    if (ticket !== sequence) return;
    records.value = response.items;
    searched.value = true;
    if (route.query.fingerprint) {
      const record =
        response.items.find(
          (item) => item.fingerprint === route.query.fingerprint,
        ) || (await api.alert(String(route.query.fingerprint)));
      if (ticket === sequence) detail.value = record;
    }
  } catch (err) {
    if (ticket === sequence) error.value = (err as Error).message;
  } finally {
    if (ticket === sequence) loading.value = false;
  }
}
watch(
  () => [project.value, workspace.refreshKey],
  () => {
    records.value = [];
    detail.value = null;
    void load();
  },
  { immediate: true },
);
function viewLogs(record: AlertRecord) {
  try {
    const query = alertLogQuery(record, project.value);
    detail.value = null;
    void router.push({ path: "/logs", query });
  } catch (error) {
    ElMessage.error((error as Error).message);
  }
}
async function reanalyze(record: AlertRecord) {
  reanalyzing.value = true;
  try {
    await api.reanalyzeAlert(record.fingerprint);
    detail.value = await api.alert(record.fingerprint);
    await load();
    ElMessage.success('已重新分析并更新修复分类。');
  } catch (e) { ElMessage.error((e as Error).message); }
  finally { reanalyzing.value = false; }
}
</script>
<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">ALERT HISTORY</div>
      <h1>告警记录</h1>
      <p>回看每次异常的处理结果，让排障经验持续积累。</p>
    </div>
    <span class="context-chip"
      ><AppIcon name="connection" :size="15" />Grafana 告警接入</span
    >
  </div>
  <div class="alert-stat-strip">
    <div>
      <span class="stat-icon"><AppIcon name="alerts" :size="20" /></span
      ><span
        >查询到的记录<strong
          >{{ searched ? records.length : "—" }}<small>条</small></strong
        ></span
      >
    </div>
    <div>
      <span class="stat-icon green"><AppIcon name="analysis" :size="20" /></span
      ><span
        >包含分析报告<strong
          >{{ searched ? reported : "—" }}<small>条</small></strong
        ></span
      >
    </div>
    <p><AppIcon name="info" :size="16" />记录会保存在后端，重启后仍可查询。</p>
  </div>
  <section class="panel">
    <form class="alert-filters" @submit.prevent="load">
      <el-input
        v-model="keyword"
        placeholder="搜索标题、标签或报告内容"
        aria-label="告警关键字"
        clearable
        ><template #prefix
          ><AppIcon name="search" :size="16" /></template></el-input
      ><el-select v-model="span" aria-label="告警时间范围"
        ><el-option label="最近 24 小时" value="24h" /><el-option
          label="最近 7 天"
          value="7d" /><el-option label="最近 30 天" value="30d" /><el-option
          label="全部时间"
          value="all" /><el-option
          label="自定义时间"
          value="custom" /></el-select
      ><span class="filter-project-label"
        ><AppIcon name="folder" :size="15" />{{ project || "全部项目" }}</span
      ><el-button type="primary" native-type="submit" :loading="loading"
        ><AppIcon v-if="!loading" name="search" :size="16" />查询记录</el-button
      >
    </form>
    <div v-if="span === 'custom'" class="custom-time alert-custom-time">
      <label
        >开始时间<input
          v-model="start"
          type="datetime-local"
          aria-label="告警开始时间" /></label
      ><span>至</span
      ><label
        >结束时间<input
          v-model="end"
          type="datetime-local"
          aria-label="告警结束时间"
      /></label>
    </div>
    <div v-if="error" class="inline-error" role="alert">
      <AppIcon name="warning" />{{ error
      }}<el-button text @click="load">重试</el-button>
    </div>
    <div v-if="loading" class="skeleton-pad">
      <el-skeleton :rows="5" animated />
    </div>
    <FeedbackState
      v-else-if="!records.length && !error"
      title="当前条件下没有告警记录"
      description="收到 Grafana 告警后，将在这里显示处理结果。你也可以调整时间或关键字再试。"
    /><el-table
      v-else-if="records.length"
      :data="records"
      class="alert-table"
      @row-click="(row: AlertRecord) => (detail = row)"
      ><el-table-column label="告警" min-width="280"
        ><template #default="{ row }"
          ><div class="alert-title">
            <span class="alert-row-icon"
              ><AppIcon name="alerts" :size="17"
            /></span>
            <div>
              <strong>{{ row.title || "未命名告警" }}</strong
              ><small>{{
                row.report?.summary ||
                (row.skipped ? "本次未重新生成分析报告" : "等待更多分析信息")
              }}</small>
            </div>
          </div></template
        ></el-table-column
      ><el-table-column label="项目 / 服务" min-width="170"
        ><template #default="{ row }"
          ><div class="two-line-cell">
            <strong>{{ row.labels.project || "—" }}</strong
            ><small>{{ row.labels.service || "—" }}</small>
          </div></template
        ></el-table-column
      ><el-table-column label="分析结果" min-width="120"
        ><template #default="{ row }"
          ><span
            class="badge"
            :class="
              row.report && !row.report.llm_skipped
                ? 'badge-green'
                : 'badge-neutral'
            "
            >{{ status(row) }}</span
          ></template
        ></el-table-column
      ><el-table-column label="错误分类" min-width="125"><template #default="{ row }"><span class="badge" :class="row.report?.classification === 'defect' ? 'badge-amber' : 'badge-neutral'">{{ classificationLabel(row.report?.classification === 'unknown' && !row.report?.classification_reason ? undefined : row.report?.classification) }}</span></template></el-table-column
      ><el-table-column label="修复进度" min-width="120"><template #default="{ row }"><span>{{ row.repair_task ? repairLabel(row.repair_task.status) : '—' }}</span></template></el-table-column
      ><el-table-column label="记录时间" width="160"
        ><template #default="{ row }"
          ><span class="mono timestamp">{{
            dateText(row.handled_at)
          }}</span></template
        ></el-table-column
      ><el-table-column width="50"
        ><template #default
          ><AppIcon name="right" :size="16" /></template></el-table-column
    ></el-table>
    <div class="panel-footer">
      <AppIcon name="info" :size="14" />最多显示最近 200
      条匹配记录；缩小时间范围可定位更早的记录。
    </div>
  </section>
  <el-drawer
    :model-value="!!detail"
    title="告警详情"
    size="min(760px, 96vw)"
    @close="detail = null"
    ><template v-if="detail"
      ><div class="alert-detail-title">
        <span class="badge badge-neutral">{{ status(detail) }}</span>
        <h2>{{ detail.title }}</h2>
        <p>{{ dateText(detail.handled_at) }}</p>
      </div>
      <div class="label-chips">
        <span v-for="(value, key) in detail.labels" :key="key"
          ><small>{{ key }}</small
          >{{ value }}</span
        >
      </div>
      <p v-if="detail.skipped" class="field-note">
        跳过原因：{{ detail.skipped }}
      </p>
      <ReportPanel v-if="detail.report" :report="detail.report" /><FeedbackState
        v-else
        title="这次通知没有生成分析报告"
        description="恢复通知、冷却期或证据不足等情况可能跳过分析，详见处理结果。"
      />
      <div class="drawer-actions">
        <el-button v-if="detail.repair_task" @click="router.push({ path: '/repairs', query: { project: detail.labels.project, task: detail.repair_task.id } })">{{ repairLabel(detail.repair_task.status) }} · 查看修复任务</el-button>
        <el-button :loading="reanalyzing" @click="reanalyze(detail)">重新分析与分类</el-button>
        <el-button
          type="primary"
          :disabled="!(detail.labels.project || project)"
          @click="viewLogs(detail)"
          ><AppIcon name="logs" />查看相关服务日志</el-button
        ><el-button @click="detail = null">关闭</el-button>
      </div></template
    ></el-drawer
  >
</template>
