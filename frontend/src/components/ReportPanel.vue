<script setup lang="ts">
import type { Report } from "../api/types";
import AppIcon from "./AppIcon.vue";
import { classificationLabel } from '../lib/repairs';
defineProps<{ report: Report }>();
const confidence = { low: "低置信度", medium: "中等置信度", high: "高置信度" };
</script>
<template>
  <div class="report-panel">
    <div class="report-meta">
      <span class="eyebrow"
        ><AppIcon name="analysis" :size="15" /> ANALYSIS REPORT</span
      ><span
        class="badge"
        :class="report.confidence === 'high' ? 'badge-green' : 'badge-neutral'"
        >{{ confidence[report.confidence] }}</span
      >
    </div>
    <div class="report-classification"><span class="badge" :class="report.classification === 'defect' ? 'badge-amber' : 'badge-neutral'">{{ classificationLabel(report.classification === 'unknown' && !report.classification_reason ? undefined : report.classification) }}</span><span v-if="report.repair_recommended" class="field-note">符合自动修复分类条件，是否入队取决于项目配置</span><p v-if="report.classification_reason">{{ report.classification_reason }}</p></div>
    <el-alert
      v-if="report.llm_skipped"
      title="没有可用于分析的日志，本次未调用模型。"
      type="info"
      :closable="false"
      show-icon
    />
    <section class="report-summary">
      <h3>分析摘要</h3>
      <p>{{ report.summary }}</p>
    </section>
    <section v-if="report.suspected_cause">
      <h4><AppIcon name="search" /> 疑似原因</h4>
      <p>{{ report.suspected_cause }}</p>
    </section>
    <section v-if="report.evidence.length">
      <h4><AppIcon name="logs" /> 日志证据</h4>
      <ol class="evidence-list">
        <li v-for="(item, index) in report.evidence" :key="index">
          <span>{{ String(index + 1).padStart(2, "0") }}</span>
          <pre>{{ item }}</pre>
        </li>
      </ol>
    </section>
    <section v-if="report.recommendations.length">
      <h4><AppIcon name="check" /> 建议操作</h4>
      <ul class="recommendation-list">
        <li v-for="(item, index) in report.recommendations" :key="index">
          <span>{{ index + 1 }}</span>
          <p>{{ item }}</p>
        </li>
      </ul>
    </section>
    <div class="report-foot">
      查询日志 {{ report.queried_line_count }} 条<span v-if="report.truncated">
        · 输入已截断</span
      >
      · 请结合日志证据核验分析结论
    </div>
  </div>
</template>
