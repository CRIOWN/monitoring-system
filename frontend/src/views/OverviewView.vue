<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { api } from "../api/client";
import type { AlertRecord } from "../api/types";
import { dateText } from "../lib/logs";
import { workspace, refreshOverview } from "../state";
import AppIcon from "../components/AppIcon.vue";
import FeedbackState from "../components/FeedbackState.vue";
const route = useRoute();
const projects = computed(() =>
  (workspace.overview?.items || []).filter(
    (item) => !route.query.project || item.project === route.query.project,
  ),
);
const totals = computed(() =>
  projects.value.reduce(
    (result, item) => ({
      errors: result.errors + item.error_count,
      warns: result.warns + item.warn_count,
      attention:
        result.attention + Number(item.error_count > 0 || item.warn_count > 0),
    }),
    { errors: 0, warns: 0, attention: 0 },
  ),
);
const max = computed(() =>
  Math.max(
    1,
    ...projects.value.map((item) => item.error_count + item.warn_count),
  ),
);
const recent = ref<AlertRecord[]>([]),
  alertError = ref(""),
  alertLoading = ref(true);
let sequence = 0;
async function loadAlerts() {
  const ticket = ++sequence;
  alertLoading.value = true;
  try {
    const result = await api.alerts({
      project: String(route.query.project || ""),
      limit: 3,
    });
    if (ticket === sequence) {
      recent.value = result.items;
      alertError.value = "";
    }
  } catch (error) {
    if (ticket === sequence) alertError.value = (error as Error).message;
  } finally {
    if (ticket === sequence) alertLoading.value = false;
  }
}
watch(() => workspace.window, refreshOverview);
watch(() => [route.query.project, workspace.refreshKey], loadAlerts);
onMounted(loadAlerts);
const number = (value: number) =>
  workspace.overview ? value.toLocaleString() : "—";
</script>
<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">WORKSPACE OVERVIEW</div>
      <h1>让每一次异常，都有迹可循<span class="title-dot">.</span></h1>
      <p>集中查看项目日志与异常，快速进入排障现场。</p>
    </div>
    <div class="heading-actions">
      <span class="quiet-text updated-text" v-if="workspace.updatedAt"
        >更新于 {{ dateText(workspace.updatedAt, true) }}</span
      ><el-select
        v-model="workspace.window"
        aria-label="总览统计时间"
        style="width: 150px"
        ><el-option label="最近 15 分钟" value="15m" /><el-option
          label="最近 1 小时"
          value="1h" /><el-option label="最近 6 小时" value="6h" /></el-select
      ><el-button @click="refreshOverview" :loading="workspace.loading"
        ><AppIcon name="refresh" />刷新</el-button
      >
    </div>
  </div>
  <el-alert
    v-if="workspace.overviewError"
    class="page-alert"
    type="error"
    :closable="false"
    show-icon
    :title="workspace.overviewError"
    :description="
      workspace.overview
        ? '下方保留上次成功数据，请刷新重试。'
        : '统计暂不可用，请检查日志服务连接。'
    "
  />
  <div class="metric-grid" :class="{ 'data-stale': !!workspace.overviewError }">
    <article class="metric-card">
      <div class="metric-label">接入项目<AppIcon name="folder" /></div>
      <div class="metric-number">
        {{
          workspace.overview
            ? projects.length.toString().padStart(2, "0")
            : "—"
        }}<span>个</span>
      </div>
      <div class="metric-note">
        <span class="status-dot dot-blue"></span>在日志服务中发现的项目
      </div>
    </article>
    <article class="metric-card">
      <div class="metric-label">ERROR 日志<AppIcon name="warning" /></div>
      <div class="metric-number error-number">
        {{ number(totals.errors) }}<span>条</span>
      </div>
      <div class="metric-note">
        <span class="status-dot dot-red"></span>当前统计窗口内的错误
      </div>
    </article>
    <article class="metric-card">
      <div class="metric-label">WARN 日志<AppIcon name="info" /></div>
      <div class="metric-number warn-number">
        {{ number(totals.warns) }}<span>条</span>
      </div>
      <div class="metric-note">
        <span class="status-dot dot-amber"></span>当前统计窗口内的警告
      </div>
    </article>
    <article class="metric-card accent-card">
      <div class="metric-label">待关注项目<AppIcon name="view" /></div>
      <div class="metric-number">
        {{ number(totals.attention) }}<span>个</span>
      </div>
      <div class="metric-note">
        {{
          workspace.overview
            ? `共 ${projects.length} 个项目中出现 ERROR 或 WARN`
            : "等待真实统计数据"
        }}<AppIcon name="right" :size="14" />
      </div>
    </article>
  </div>
  <div class="overview-main-grid">
    <section class="panel project-panel">
      <div class="panel-heading">
        <div>
          <h2>
            项目运行概况 <span class="count-label">{{ projects.length }}</span>
          </h2>
          <p>按异常数量排序，点击项目继续检索日志</p>
        </div>
        <router-link
          :to="{ path: '/logs', query: route.query }"
          class="text-link"
          >日志检索<AppIcon name="right" :size="14"
        /></router-link>
      </div>
      <div v-if="workspace.loading && !workspace.overview" class="skeleton-pad">
        <el-skeleton :rows="4" animated />
      </div>
      <FeedbackState
        v-else-if="!workspace.overview && workspace.overviewError"
        title="项目统计加载失败"
        :description="workspace.overviewError"
        error
        @retry="refreshOverview"
      />
      <FeedbackState
        v-else-if="!projects.length"
        title="还没有发现项目日志"
        description="容器日志接入后，项目及异常统计会显示在这里。"
      />
      <el-table v-else :data="projects" class="project-table"
        ><el-table-column label="项目" min-width="190"
          ><template #default="{ row }"
            ><router-link
              :to="{ path: '/logs', query: { project: row.project } }"
              class="project-cell"
              ><span class="project-symbol"
                ><AppIcon name="folder" :size="18" /></span
              ><span
                ><strong>{{ row.project }}</strong
                ><small>日志项目</small></span
              ></router-link
            ></template
          ></el-table-column
        ><el-table-column label="状态" min-width="110"
          ><template #default="{ row }"
            ><span
              class="badge"
              :class="
                row.error_count
                  ? 'badge-red'
                  : row.warn_count
                    ? 'badge-amber'
                    : 'badge-green'
              "
              ><span class="status-dot"></span
              >{{
                row.error_count
                  ? "发现错误"
                  : row.warn_count
                    ? "存在警告"
                    : "无错误警告"
              }}</span
            ></template
          ></el-table-column
        ><el-table-column label="ERROR" width="85" align="right"
          ><template #default="{ row }"
            ><span :class="row.error_count ? 'error-number' : 'quiet-text'">{{
              row.error_count.toLocaleString()
            }}</span></template
          ></el-table-column
        ><el-table-column label="WARN" width="80" align="right"
          ><template #default="{ row }"
            ><span :class="row.warn_count ? 'warn-number' : 'quiet-text'">{{
              row.warn_count.toLocaleString()
            }}</span></template
          ></el-table-column
        ><el-table-column width="74" align="right"
          ><template #default="{ row }"
            ><router-link
              :to="{ path: '/logs', query: { project: row.project } }"
              class="row-arrow"
              :aria-label="`查看 ${row.project} 的日志`"
              ><AppIcon
                name="right" /></router-link></template></el-table-column
      ></el-table>
      <div class="panel-footer">
        <AppIcon name="info" :size="14" />异常计数来自 Loki
        聚合查询，非当前页面采样。
      </div>
    </section>
    <section class="panel distribution-panel">
      <div class="panel-heading">
        <div>
          <h2>异常分布</h2>
          <p>当前窗口 · 按项目统计</p>
        </div>
        <AppIcon name="overview" />
      </div>
      <div class="legend">
        <span><i class="legend-red"></i>ERROR</span
        ><span><i class="legend-amber"></i>WARN</span>
      </div>
      <div v-if="projects.length" class="project-bars">
        <div
          v-for="project in projects.slice(0, 6)"
          :key="project.project"
          class="project-bar"
        >
          <div>
            <span :title="project.project">{{ project.project }}</span
            ><strong>{{ project.error_count + project.warn_count }}</strong>
          </div>
          <div class="bar-track">
            <i
              class="bar-error"
              :style="{ width: (project.error_count / max) * 100 + '%' }"
            ></i
            ><i
              class="bar-warn"
              :style="{ width: (project.warn_count / max) * 100 + '%' }"
            ></i>
          </div>
        </div>
      </div>
      <FeedbackState v-else title="暂无统计数据" />
      <div class="distribution-note">
        <span class="subtle-icon"><AppIcon name="analysis" :size="20" /></span>
        <div>
          <strong>让日志成为排障线索</strong>
          <p>选中关键日志后，交给 AI 分析原因与处理建议。</p>
        </div>
        <router-link
          :to="{ path: '/analysis', query: route.query }"
          class="row-arrow"
          aria-label="进入 AI 分析"
          ><AppIcon name="right"
        /></router-link>
      </div>
    </section>
  </div>
  <section class="panel recent-panel">
    <div class="panel-heading">
      <div>
        <h2>最近告警</h2>
        <p>查看已接收告警的处理结果与分析报告</p>
      </div>
      <router-link
        :to="{ path: '/alerts', query: route.query }"
        class="text-link"
        >全部记录<AppIcon name="right" :size="14"
      /></router-link>
    </div>
    <div v-if="alertLoading" class="skeleton-pad">
      <el-skeleton :rows="2" animated />
    </div>
    <div v-else-if="alertError" class="inline-error" role="alert">
      <AppIcon name="info" />{{ alertError
      }}<el-button text @click="loadAlerts">重试</el-button>
    </div>
    <div v-else-if="!recent.length" class="recent-empty">
      <span class="empty-check"><AppIcon name="check" :size="22" /></span>
      <div>
        <strong>暂无告警记录</strong>
        <p>收到 Grafana 告警后，处理结果会显示在这里。</p>
      </div>
      <span class="quiet-text">GRAFANA → ANALYSIS</span>
    </div>
    <router-link
      v-for="item in recent"
      :key="item.fingerprint"
      :to="{
        path: '/alerts',
        query: {
          project: item.labels.project || undefined,
          fingerprint: item.fingerprint,
        },
      }"
      class="recent-row"
      ><span class="alert-row-icon"><AppIcon name="alerts" /></span>
      <div>
        <strong>{{ item.title }}</strong
        ><small
          >{{ item.labels.project || "未标注项目" }}<span> / </span
          >{{ item.labels.service || "未标注服务" }}</small
        >
      </div>
      <span class="badge badge-neutral">{{
        item.report ? "已有报告" : "已记录"
      }}</span
      ><time>{{ dateText(item.handled_at) }}</time
      ><AppIcon name="right" :size="15"
    /></router-link>
  </section>
</template>
