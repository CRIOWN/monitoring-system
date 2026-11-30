<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { api } from "../api/client";
import type {
  GrafanaConnections,
  GrafanaSettings,
  GrafanaSettingsInput,
} from "../api/types";
import { grafanaLink, normalizeIntegration } from "../lib/integration";
import { reconcileSave } from "../lib/workflows";
import { workspace, refreshOverview } from "../state";
import AppIcon from "./AppIcon.vue";
import FeedbackState from "./FeedbackState.vue";

const emit = defineEmits<{ "dirty-change": [value: boolean] }>();
const form = reactive<GrafanaSettingsInput>({ grafana_url: "", loki_url: "" });
const saved = ref<GrafanaSettings | null>(null),
  baseline = ref(""),
  error = ref("");
const loading = ref(true),
  saving = ref(false),
  testing = ref(false);
const connections = ref<GrafanaConnections | null>(null);
const dirty = computed(
  () => !!saved.value && JSON.stringify(form) !== baseline.value,
);
const openUrl = computed(() => grafanaLink(saved.value?.grafana_url || ""));
const source = computed(() =>
  saved.value?.source === "database"
    ? "已保存配置"
    : saved.value?.source === "environment"
      ? "环境变量"
      : "本地默认地址",
);
let testSequence = 0;
watch(dirty, (value) => emit("dirty-change", value), { immediate: true });
watch(form, () => {
  testSequence++;
  testing.value = false;
  connections.value = null;
});
onMounted(load);
onUnmounted(() => {
  testSequence++;
});
async function load() {
  loading.value = true;
  error.value = "";
  try {
    saved.value = await api.grafana();
    Object.assign(form, {
      grafana_url: saved.value.grafana_url,
      loki_url: saved.value.loki_url,
    });
    baseline.value = JSON.stringify(form);
  } catch (err) {
    error.value = (err as Error).message;
  } finally {
    loading.value = false;
  }
}
async function testConnection() {
  let body: GrafanaSettingsInput;
  try {
    body = normalizeIntegration(form);
  } catch (err) {
    error.value = (err as Error).message;
    return;
  }
  const ticket = ++testSequence;
  testing.value = true;
  connections.value = null;
  error.value = "";
  try {
    const result = await api.testGrafana(body);
    if (ticket === testSequence) connections.value = result;
  } catch (err) {
    if (ticket === testSequence) error.value = (err as Error).message;
  } finally {
    if (ticket === testSequence) testing.value = false;
  }
}
async function save() {
  if (saving.value) return;
  error.value = "";
  try {
    const submitted = { ...form },
      body = normalizeIntegration(submitted);
    saving.value = true;
    saved.value = await api.saveGrafana(body);
    const result = reconcileSave(form, submitted, {
      grafana_url: saved.value.grafana_url,
      loki_url: saved.value.loki_url,
    });
    Object.assign(form, result.value);
    baseline.value = result.baseline;
    workspace.overview = null;
    workspace.overviewError = "";
    void refreshOverview();
    ElMessage.success(
      dirty.value
        ? "接入配置已保存，后续编辑尚未保存。"
        : "接入配置已保存，新查询立即使用该 Loki 地址。",
    );
  } catch (err) {
    error.value = (err as Error).message;
  } finally {
    saving.value = false;
  }
}
</script>
<template>
  <section class="panel settings-panel grafana-settings-panel">
    <div class="panel-heading">
      <div>
        <h2>Grafana 接入</h2>
        <p>连接可视化控制台与日志数据源</p>
      </div>
      <span class="badge badge-neutral"
        ><AppIcon name="connection" :size="12" />接入配置</span
      >
    </div>
    <div v-if="loading" class="skeleton-pad">
      <el-skeleton :rows="6" animated />
    </div>
    <FeedbackState
      v-else-if="!saved"
      title="接入配置读取失败"
      :description="error"
      error
      @retry="load"
    />
    <form v-else class="settings-form" @submit.prevent="save">
      <el-alert
        v-if="error"
        :title="error"
        type="error"
        :closable="false"
        show-icon
      />
      <div class="settings-explainer">
        <AppIcon name="connection" :size="22" />
        <p>
          Grafana 提供仪表盘与日志探索入口；本工作台的日志检索直接连接
          Loki。两个地址分别配置，保存后新的查询会使用指定的数据源。
        </p>
      </div>
      <label class="form-label"
        >Grafana 地址 <span class="required">*</span></label
      >
      <el-input
        v-model="form.grafana_url"
        placeholder="http://127.0.0.1:3000"
        aria-label="Grafana 地址"
        required
        clearable
      />
      <p class="field-note">
        用于打开 Grafana 和测试健康状态，支持 /grafana 等反向代理子路径。
      </p>
      <label class="form-label"
        >Loki 地址 <span class="required">*</span></label
      >
      <el-input
        v-model="form.loki_url"
        placeholder="http://127.0.0.1:3100"
        aria-label="Loki 地址"
        required
        clearable
      />
      <p class="field-note">
        填写后端可访问的 Loki 根地址，不要附加 /loki/api/v1/query 或 /push。
      </p>
      <div class="integration-test-actions">
        <el-button :loading="testing" :disabled="saving" @click="testConnection"
          ><AppIcon
            v-if="!testing"
            name="connection"
            :size="15"
          />测试连接</el-button
        ><a
          v-if="openUrl"
          :href="openUrl"
          target="_blank"
          rel="noopener noreferrer"
          class="el-button grafana-open-link"
          ><AppIcon name="external" :size="15" />打开 Grafana</a
        ><el-button v-else disabled>打开 Grafana</el-button
        ><span class="field-note">测试当前输入，不保存配置</span>
      </div>
      <div v-if="connections" class="integration-results" aria-live="polite">
        <div
          v-for="(result, name) in connections"
          :key="name"
          class="integration-result"
          :class="result.ok ? 'connection-ok' : 'connection-failed'"
        >
          <span class="integration-result-icon"
            ><AppIcon :name="result.ok ? 'check' : 'warning'" :size="18"
          /></span>
          <div>
            <strong>{{ name === "grafana" ? "Grafana" : "Loki" }}</strong>
            <p>{{ result.message }}</p>
          </div>
          <span
            class="badge"
            :class="result.ok ? 'badge-green' : 'badge-red'"
            >{{ result.ok ? "连接正常" : "连接失败" }}</span
          >
        </div>
      </div>
      <p class="field-note integration-network-note">
        <AppIcon name="info" :size="14" />连接测试从后端发起；浏览器打开 Grafana
        时仍需能访问该地址。测试只检查服务健康，不修改 Grafana
        数据源、告警或通知。
      </p>
      <p v-if="dirty" class="field-note warning-text">
        地址尚未保存。“打开 Grafana”使用上次保存的地址。
      </p>
      <div class="settings-save">
        <span><AppIcon name="info" :size="14" />配置来源：{{ source }}</span
        ><el-button type="primary" native-type="submit" :loading="saving"
          ><AppIcon
            v-if="!saving"
            name="check"
            :size="16"
          />保存接入配置</el-button
        >
      </div>
    </form>
  </section>
</template>
