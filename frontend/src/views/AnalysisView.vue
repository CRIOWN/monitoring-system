<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { api } from "../api/client";
import type { Report } from "../api/types";
import { download, type Filters } from "../lib/logs";
import { analysisPayload } from "../lib/workflows";
import { analysisDraft, workspace } from "../state";
import AppIcon from "../components/AppIcon.vue";
import QueryFilters from "../components/QueryFilters.vue";
import ReportPanel from "../components/ReportPanel.vue";
import FeedbackState from "../components/FeedbackState.vue";
const route = useRoute();
const mode = ref("paste"),
  text = ref(""),
  question = ref(""),
  report = ref<Report | null>(null),
  error = ref(""),
  loading = ref(false),
  keySet = ref<boolean | null>(null);
const filters = ref<Filters>({
  project: String(route.query.project || ""),
  service: String(route.query.service || ""),
  span: "15m",
  severity: "error",
  limit: 100,
});
const project = computed(() => String(route.query.project || ""));
const canRun = computed(() =>
  mode.value === "paste" ? !!text.value.trim() : !!project.value,
);
let sequence = 0;
function applyDraft() {
  if (analysisDraft.value) {
    text.value = analysisDraft.value.text;
    mode.value = "paste";
    analysisDraft.value = null;
  }
}
watch(
  () => route.query.project,
  (value) => {
    sequence++;
    loading.value = false;
    report.value = null;
    error.value = "";
    text.value = "";
    filters.value.project = String(value || "");
    applyDraft();
  },
);
watch(() => analysisDraft.value, applyDraft, { immediate: true });
void api
  .llm()
  .then((value) => {
    keySet.value = value.api_key_set;
  })
  .catch(() => {
    keySet.value = null;
  });
onUnmounted(() => {
  sequence++;
});
async function analyze() {
  if (!canRun.value || loading.value) return;
  let body: Parameters<typeof api.analyze>[0];
  try {
    body = analysisPayload(
      mode.value,
      filters.value,
      text.value,
      question.value,
    );
  } catch (err) {
    error.value = (err as Error).message;
    return;
  }
  const ticket = ++sequence;
  loading.value = true;
  error.value = "";
  report.value = null;
  try {
    const result = await api.analyze(body);
    if (ticket === sequence) report.value = result;
  } catch (err) {
    if (ticket === sequence) error.value = (err as Error).message;
  } finally {
    if (ticket === sequence) loading.value = false;
  }
}
function exportReport() {
  if (report.value)
    download(
      "analysis-report.json",
      JSON.stringify(report.value, null, 2),
      "application/json",
    );
}
</script>
<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">AI INVESTIGATION</div>
      <h1>把异常，变成可执行的线索</h1>
      <p>结合日志证据定位疑似原因，生成清晰的排障建议。</p>
    </div>
    <span class="context-chip"
      ><AppIcon name="analysis" :size="16" />AI 辅助排障</span
    >
  </div>
  <el-alert
    v-if="keySet === false"
    class="page-alert"
    type="warning"
    :closable="false"
    show-icon
    ><template #title
      >模型尚未配置，请先前往
      <router-link to="/settings?tab=llm" class="text-link"
        >系统设置</router-link
      >
      填写接口、模型和密钥。</template
    ></el-alert
  >
  <div class="analysis-grid">
    <section class="panel analysis-input">
      <div class="panel-heading">
        <div>
          <h2>提供分析线索</h2>
          <p>{{ project || "未选择项目，可直接粘贴日志分析" }}</p>
        </div>
        <span class="step-tag">01</span>
      </div>
      <div class="analysis-form">
        <el-radio-group v-model="mode" class="mode-switch" :disabled="loading"
          ><el-radio-button value="paste">粘贴 / 选中日志</el-radio-button
          ><el-radio-button value="query"
            >按条件查询</el-radio-button
          ></el-radio-group
        ><template v-if="mode === 'paste'"
          ><label class="form-label"
            >日志内容<span>支持堆栈、多行与 JSON 日志</span></label
          ><el-input
            v-model="text"
            type="textarea"
            :rows="14"
            resize="vertical"
            placeholder="粘贴报错日志，或在日志检索中选中日志后送入分析…"
            aria-label="待分析日志"
            :disabled="loading"
          />
          <div class="input-foot">
            <span>{{ text.length.toLocaleString() }} 字符</span
            ><button
              class="text-button"
              :disabled="loading || !text"
              @click="text = ''"
            >
              清空内容
            </button>
          </div></template
        ><QueryFilters
          v-else
          v-model="filters"
          :loading="loading"
          action-label="查询并分析"
          @submit="analyze"
        /><label class="form-label question-label"
          >你想了解什么？<span>可选</span></label
        ><el-input
          v-model="question"
          type="textarea"
          :rows="3"
          resize="vertical"
          placeholder="例如：错误可能由什么引起？优先检查哪些配置？"
          aria-label="分析问题"
          :disabled="loading"
        /><el-button
          v-if="mode === 'paste'"
          type="primary"
          class="full-width analyze-button"
          :loading="loading"
          :disabled="!canRun"
          @click="analyze"
          ><AppIcon v-if="!loading" name="analysis" />{{
            loading ? "正在分析日志…" : "开始分析"
          }}<AppIcon name="right" :size="14"
        /></el-button>
        <div class="analysis-security">
          <AppIcon
            name="info"
            :size="14"
          />日志将发送给已配置的模型服务。分析结论需结合证据核验。
        </div>
      </div>
    </section>
    <section class="panel analysis-output">
      <div class="panel-heading">
        <div>
          <h2>分析报告</h2>
          <p>摘要、原因、证据与建议，一目了然</p>
        </div>
        <el-button v-if="report" size="small" @click="exportReport"
          ><AppIcon name="download" :size="15" />导出</el-button
        ><span v-else class="step-tag">02</span>
      </div>
      <div v-if="loading" class="analysis-loading">
        <span class="ai-orbit"><AppIcon name="analysis" :size="34" /></span>
        <h3>正在梳理日志中的线索</h3>
        <p>模型正在关联报错与上下文，请稍候。</p>
        <el-skeleton :rows="5" animated />
      </div>
      <FeedbackState
        v-else-if="error"
        title="本次分析未完成"
        :description="error"
        error
        @retry="analyze"
      /><ReportPanel v-else-if="report" :report="report" />
      <div v-else class="analysis-placeholder">
        <div class="analysis-illustration">
          <span></span><span></span><span></span
          ><AppIcon name="analysis" :size="34" />
        </div>
        <h3>下一步，让证据说话</h3>
        <p>提供日志并开始分析后，报告将在这里生成。</p>
        <div class="analysis-steps">
          <div>
            <span>1</span><strong>定位异常</strong
            ><small>梳理报错与调用上下文</small>
          </div>
          <div>
            <span>2</span><strong>关联证据</strong
            ><small>保留支持判断的日志片段</small>
          </div>
          <div>
            <span>3</span><strong>给出建议</strong
            ><small>明确接下来的检查方向</small>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
