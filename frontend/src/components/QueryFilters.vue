<script setup lang="ts">
import { onUnmounted, ref, watch } from "vue";
import { api } from "../api/client";
import type { Labels } from "../api/types";
import { buildQuery, type Filters } from "../lib/logs";
import AppIcon from "./AppIcon.vue";
const model = defineModel<Filters>({ required: true });
defineProps<{ loading?: boolean; actionLabel?: string }>();
defineEmits<{ submit: [] }>();
const labels = ref<Labels | null>(null),
  labelError = ref("");
let timer: ReturnType<typeof setTimeout> | undefined,
  sequence = 0;
watch(
  () => [
    model.value.project,
    model.value.span,
    model.value.start,
    model.value.end,
  ],
  () => {
    const ticket = ++sequence;
    clearTimeout(timer);
    labels.value = null;
    labelError.value = "";
    if (!model.value.project) return;
    timer = setTimeout(async () => {
      try {
        const query = buildQuery(model.value);
        const result = await api.labels(query.project, query.start, query.end);
        if (ticket === sequence) labels.value = result;
      } catch (error) {
        if (ticket === sequence) labelError.value = (error as Error).message;
      }
    }, 250);
  },
  { immediate: true },
);
onUnmounted(() => {
  sequence++;
  clearTimeout(timer);
});
</script>
<template>
  <form class="query-filters" @submit.prevent="$emit('submit')">
    <div class="filter-heading">
      <span><AppIcon name="filter" :size="16" /> 查询条件</span>
      <div class="time-range">
        <AppIcon name="clock" :size="15" /><el-select
          v-model="model.span"
          aria-label="查询时间范围"
          ><el-option
            v-for="item in [
              { value: '15m', label: '最近 15 分钟' },
              { value: '1h', label: '最近 1 小时' },
              { value: '6h', label: '最近 6 小时' },
              { value: '24h', label: '最近 24 小时' },
              { value: '7d', label: '最近 7 天' },
              { value: 'custom', label: '自定义时间' },
            ]"
            :key="item.value"
            :value="item.value"
            :label="item.label"
        /></el-select>
      </div>
    </div>
    <div v-if="model.span === 'custom'" class="custom-time">
      <label
        >开始时间<input
          v-model="model.start"
          type="datetime-local"
          aria-label="开始时间"
          required /></label
      ><span>至</span
      ><label
        >结束时间<input
          v-model="model.end"
          type="datetime-local"
          aria-label="结束时间"
          required /></label
      ><small>按浏览器所在时区查询</small>
    </div>
    <div class="filter-grid">
      <label
        >环境<el-select
          v-model="model.environment"
          placeholder="全部环境"
          aria-label="环境"
          clearable
          filterable
          allow-create
          ><el-option
            v-for="value in labels?.environments || []"
            :key="value"
            :label="value"
            :value="value" /></el-select
      ></label>
      <label
        >服务<el-select
          v-model="model.service"
          placeholder="全部服务"
          aria-label="服务"
          clearable
          filterable
          allow-create
          ><el-option
            v-for="value in labels?.services || []"
            :key="value"
            :label="value"
            :value="value" /></el-select
      ></label>
      <label
        >主机<el-select
          v-model="model.host"
          placeholder="全部主机"
          aria-label="主机"
          clearable
          filterable
          allow-create
          ><el-option
            v-for="value in labels?.hosts || []"
            :key="value"
            :label="value"
            :value="value" /></el-select
      ></label>
      <label
        >日志级别<el-select
          v-model="model.severity"
          placeholder="全部级别"
          aria-label="日志级别"
          ><el-option label="全部级别" value="" /><el-option
            label="ERROR"
            value="error" /><el-option label="WARN" value="warn" /></el-select
      ></label>
      <label
        >返回条数<el-input-number
          v-model="model.limit"
          :min="1"
          :max="500"
          controls-position="right"
          aria-label="返回条数"
      /></label>
    </div>
    <div class="search-row">
      <el-input
        v-model="model.keyword"
        placeholder="搜索日志内容，如 Exception、连接超时…"
        clearable
        aria-label="日志关键字"
        ><template #prefix
          ><AppIcon name="search" :size="16" /></template></el-input
      ><el-input
        v-model="model.trace"
        placeholder="Trace ID（可选）"
        clearable
        aria-label="Trace ID"
      /><el-button
        type="primary"
        native-type="submit"
        :loading="loading"
        :disabled="!model.project"
        ><AppIcon v-if="!loading" name="search" :size="16" />{{
          actionLabel || "查询日志"
        }}</el-button
      >
    </div>
    <p v-if="labelError" class="field-note warning-text">
      筛选项加载失败：{{ labelError }} 可手动输入服务、环境或主机。
    </p>
  </form>
</template>
