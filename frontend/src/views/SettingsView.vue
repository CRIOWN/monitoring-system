<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { api } from "../api/client";
import { reconcileSave } from "../lib/workflows";
import type { CodeSettings, LlmSettings, MailItem } from "../api/types";
import AppIcon from "../components/AppIcon.vue";
import FeedbackState from "../components/FeedbackState.vue";
import GrafanaSettingsPanel from "../components/GrafanaSettingsPanel.vue";
import RepairSettingsPanel from "../components/RepairSettingsPanel.vue";
import GitCredentialsPanel from '../components/GitCredentialsPanel.vue';
import LocalAgentsPanel from '../components/LocalAgentsPanel.vue';
import ManagementAccess from '../components/ManagementAccess.vue';
const grafanaDirty = ref(false);
const repairDirty = ref(false);
const credentialsDirty = ref(false), agentsDirty = ref(false), managementRevision = ref(0);
const route = useRoute(),
  router = useRouter();
const tab = computed({
  get: () =>
    ["llm", "code", "mail", "grafana", "repair", "credentials", "agents"].includes(String(route.query.tab))
      ? String(route.query.tab)
      : "llm",
  set: (value) => {
    void router.replace({ query: { ...route.query, tab: value } });
  },
});
const llm = reactive({
  base_url: "",
  model: "",
  timeout_seconds: 60,
  api_key: "",
});
const llmInfo = ref<LlmSettings | null>(null),
  code = reactive<CodeSettings>({ enabled: false, roots: [] }),
  mail = ref<MailItem[]>([]);
const busy = reactive({ llm: false, code: false, mail: false }),
  errors = reactive({ llm: "", code: "", mail: "" }),
  loaded = reactive({ llm: false, code: false, mail: false }),
  saving = ref("");
const baseline = reactive({ llm: "", code: "", mail: "" });
const snapshot = (key: string) =>
  JSON.stringify(key === "llm" ? llm : key === "code" ? code : mail.value);
const dirty = computed(
  () =>
    grafanaDirty.value || repairDirty.value || credentialsDirty.value || agentsDirty.value ||
    (["llm", "code", "mail"] as const).some(
      (key) => loaded[key] && snapshot(key) !== baseline[key],
    ),
);
function unloaded(event: BeforeUnloadEvent) {
  if (dirty.value) {
    event.preventDefault();
    event.returnValue = "";
  }
}
onMounted(() => {
  void loadLlm();
  void loadCode();
  void loadMail();
  window.addEventListener("beforeunload", unloaded);
});
onUnmounted(() => window.removeEventListener("beforeunload", unloaded));
onBeforeRouteLeave(async () => {
  if (!dirty.value) return true;
  try {
    await ElMessageBox.confirm(
      "还有未保存的配置，离开后这些修改会丢失。",
      "离开设置页面？",
      {
        confirmButtonText: "离开",
        cancelButtonText: "继续编辑",
        type: "warning",
      },
    );
    return true;
  } catch {
    return false;
  }
});
async function loadLlm() {
  busy.llm = true;
  errors.llm = "";
  try {
    const value = await api.llm();
    llmInfo.value = value;
    Object.assign(llm, {
      base_url: value.base_url,
      model: value.model,
      timeout_seconds: value.timeout_seconds,
      api_key: "",
    });
    loaded.llm = true;
    baseline.llm = snapshot("llm");
  } catch (error) {
    errors.llm = (error as Error).message;
  } finally {
    busy.llm = false;
  }
}
async function loadCode() {
  busy.code = true;
  errors.code = "";
  try {
    Object.assign(code, await api.code());
    loaded.code = true;
    baseline.code = snapshot("code");
  } catch (error) {
    errors.code = (error as Error).message;
  } finally {
    busy.code = false;
  }
}
async function loadMail() {
  busy.mail = true;
  errors.mail = "";
  try {
    mail.value = (await api.mail()).items;
    loaded.mail = true;
    baseline.mail = snapshot("mail");
  } catch (error) {
    errors.mail = (error as Error).message;
  } finally {
    busy.mail = false;
  }
}
async function saveLlm() {
  if (saving.value) return;
  errors.llm = "";
  try {
    const url = new URL(llm.base_url.trim());
    if (!["http:", "https:"].includes(url.protocol))
      throw new Error("API 地址须使用 http:// 或 https://。");
    if (!llm.model.trim()) throw new Error("请填写模型名称。");
    if (!llmInfo.value?.api_key_set && !llm.api_key.trim())
      throw new Error("请填写 API 密钥。");
    if (llm.timeout_seconds < 1 || llm.timeout_seconds > 300)
      throw new Error("超时须为 1–300 秒。");
    saving.value = "llm";
    const submitted = JSON.parse(JSON.stringify(llm)) as typeof llm;
    llmInfo.value = await api.saveLlm({
      base_url: submitted.base_url.trim(),
      model: submitted.model.trim(),
      timeout_seconds: submitted.timeout_seconds,
      api_key: submitted.api_key.trim() || undefined,
    });
    const result = reconcileSave(llm, submitted, {
      base_url: llmInfo.value.base_url,
      model: llmInfo.value.model,
      timeout_seconds: llmInfo.value.timeout_seconds,
      api_key: "",
    });
    Object.assign(llm, result.value);
    baseline.llm = result.baseline;
    ElMessage.success("模型配置已保存，下次分析生效。");
  } catch (error) {
    errors.llm =
      error instanceof TypeError
        ? "请输入有效的 API 地址。"
        : (error as Error).message;
  } finally {
    saving.value = "";
  }
}
async function saveCode() {
  if (saving.value) return;
  errors.code = "";
  try {
    const rows = code.roots.filter(
      (row) => row.service.trim() || row.root_path.trim(),
    );
    if (rows.some((row) => !row.service.trim() || !row.root_path.trim()))
      throw new Error("每行都需要服务名称和源码目录。");
    saving.value = "code";
    const submitted = JSON.parse(JSON.stringify(code)) as CodeSettings;
    const persisted = await api.saveCode({
      enabled: submitted.enabled,
      roots: rows,
    });
    const result = reconcileSave(code, submitted, persisted);
    Object.assign(code, result.value);
    baseline.code = result.baseline;
    ElMessage.success("源码查找配置已保存。");
  } catch (error) {
    errors.code = (error as Error).message;
  } finally {
    saving.value = "";
  }
}
async function saveMail() {
  if (saving.value) return;
  errors.mail = "";
  try {
    const rows = mail.value.filter(
      (row) => row.project.trim() || row.address.trim(),
    );
    if (
      rows.some(
        (row) =>
          !row.project.trim() ||
          !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(row.address.trim()),
      )
    )
      throw new Error("请填写项目名称和有效的收件邮箱。");
    saving.value = "mail";
    const submitted = JSON.parse(JSON.stringify(mail.value)) as MailItem[];
    const persisted = (await api.saveMail(rows)).items;
    const result = reconcileSave(mail.value, submitted, persisted);
    mail.value = result.value;
    baseline.mail = result.baseline;
    ElMessage.success("项目邮箱已保存。");
  } catch (error) {
    errors.mail = (error as Error).message;
  } finally {
    saving.value = "";
  }
}
</script>
<template>
  <div class="page-heading">
    <div>
      <div class="eyebrow">WORKSPACE SETTINGS</div>
      <h1>系统设置</h1>
      <p>配置分析能力与通知方式，让工作台贴合你的排障流程。</p>
    </div>
    <span v-if="dirty" class="badge badge-amber"
      ><span class="status-dot"></span>有未保存修改</span
    ><span v-else class="context-chip"
      ><AppIcon name="settings" :size="15" />配置中心</span
    >
  </div>
  <ManagementAccess />
  <div class="settings-layout">
    <nav class="settings-nav" aria-label="设置分类">
      <button
        v-for="item in [
          {
            value: 'llm',
            icon: 'analysis',
            label: '模型接口',
            sub: 'AI 模型与连接参数',
          },
          {
            value: 'grafana',
            icon: 'connection',
            label: 'Grafana 接入',
            sub: '控制台与日志数据源',
          },
          {
            value: 'code',
            icon: 'folder',
            label: '源码查找',
            sub: '本地 Java 源码定位',
          },
          {
            value: 'mail',
            icon: 'alerts',
            label: '通知邮箱',
            sub: '按项目配置报告收件人',
          },
          { value: 'repair', icon: 'connection', label: '自动修复', sub: 'Git 仓库、分支与验证' },
          { value: 'credentials', icon: 'folder', label: 'Git 凭据', sub: '私有仓库登录与加密保存' },
          { value: 'agents', icon: 'analysis', label: '本地 Agent', sub: '执行器管理与可用性检查' },
        ]"
        :key="item.value"
        :class="{ active: tab === item.value }"
        @click="tab = item.value"
      >
        <AppIcon :name="item.icon" :size="20" /><span
          ><strong>{{ item.label }}</strong
          ><small>{{ item.sub }}</small></span
        ><AppIcon name="right" :size="14" />
      </button>
      <div class="settings-tip">
        <AppIcon name="info" :size="18" />
        <p>保存后，新的配置会在下一次查询或分析时生效。</p>
      </div>
    </nav>
    <RepairSettingsPanel v-show="tab === 'repair'" :management-revision="managementRevision" @dirty="repairDirty = $event" />
    <GitCredentialsPanel v-show="tab === 'credentials'" @dirty="credentialsDirty = $event" @changed="managementRevision++" />
    <LocalAgentsPanel v-show="tab === 'agents'" @dirty="agentsDirty = $event" @changed="managementRevision++" />
    <section v-if="tab === 'llm'" class="panel settings-panel">
      <div class="panel-heading">
        <div>
          <h2>模型接口</h2>
          <p>连接 OpenAI 兼容的模型服务</p>
        </div>
        <span
          class="badge"
          :class="llmInfo?.api_key_set ? 'badge-green' : 'badge-neutral'"
          >{{ llmInfo?.api_key_set ? "已配置密钥" : "待配置" }}</span
        >
      </div>
      <div v-if="busy.llm" class="skeleton-pad">
        <el-skeleton :rows="6" animated />
      </div>
      <FeedbackState
        v-else-if="!loaded.llm"
        title="配置读取失败"
        :description="errors.llm"
        error
        @retry="loadLlm"
      />
      <form v-else class="settings-form" @submit.prevent="saveLlm">
        <el-alert
          v-if="errors.llm"
          :title="errors.llm"
          type="error"
          :closable="false"
          show-icon
        /><label class="form-label"
          >API 地址 <span class="required">*</span></label
        ><el-input
          v-model="llm.base_url"
          placeholder="https://api.example.com/v1"
          aria-label="模型 API 地址"
          required
        />
        <p class="field-note">
          填写完整的 OpenAI 兼容接口地址，通常以 /v1 结尾。
        </p>
        <label class="form-label"
          >API 密钥 <span class="required">*</span></label
        ><el-input
          v-model="llm.api_key"
          type="password"
          show-password
          autocomplete="new-password"
          :placeholder="
            llmInfo?.api_key_set ? '已配置，留空保留现有密钥' : '输入 API 密钥'
          "
          aria-label="模型 API 密钥"
        />
        <p class="field-note">密钥只提交给后端保存，页面不回显已有密钥。</p>
        <div class="settings-field-row">
          <div>
            <label class="form-label"
              >模型名称 <span class="required">*</span></label
            ><el-input
              v-model="llm.model"
              placeholder="填写服务商提供的模型名称"
              aria-label="模型名称"
              required
            />
          </div>
          <div>
            <label class="form-label">请求超时</label
            ><el-input-number
              v-model="llm.timeout_seconds"
              :min="1"
              :max="300"
              controls-position="right"
              aria-label="模型请求超时"
            /><span class="field-note"> 秒</span>
          </div>
        </div>
        <div class="settings-save">
          <span
            ><AppIcon name="info" :size="14" />配置来源：{{
              llmInfo?.source === "file"
                ? "已保存配置"
                : llmInfo?.source === "env"
                  ? "环境变量"
                  : "尚未配置"
            }}</span
          ><el-button
            type="primary"
            native-type="submit"
            :loading="saving === 'llm'"
            ><AppIcon
              v-if="saving !== 'llm'"
              name="check"
              :size="16"
            />保存模型配置</el-button
          >
        </div>
      </form>
    </section>
    <section v-else-if="tab === 'code'" class="panel settings-panel">
      <div class="panel-heading">
        <div>
          <h2>源码查找</h2>
          <p>根据 Java 堆栈定位本机源码，辅助模型分析</p>
        </div>
        <el-switch
          v-model="code.enabled"
          aria-label="启用源码查找"
          :disabled="!loaded.code"
        />
      </div>
      <div v-if="busy.code" class="skeleton-pad">
        <el-skeleton :rows="6" animated />
      </div>
      <FeedbackState
        v-else-if="!loaded.code"
        title="配置读取失败"
        :description="errors.code"
        error
        @retry="loadCode"
      />
      <div v-else class="settings-form">
        <el-alert
          v-if="errors.code"
          :title="errors.code"
          type="error"
          :closable="false"
          show-icon
        />
        <div class="settings-explainer">
          <AppIcon name="folder" :size="22" />
          <p>
            同一服务可配置多个源码目录。目录由后端进程读取；未找到源码时仍继续日志分析。
          </p>
        </div>
        <div class="editable-header">
          <span>服务名称</span><span>源码目录</span><span></span>
        </div>
        <div
          v-for="(row, index) in code.roots"
          :key="index"
          class="editable-row"
        >
          <el-input
            v-model="row.service"
            placeholder="gateway-service"
            :aria-label="`服务名称 ${index + 1}`"
          /><el-input
            v-model="row.root_path"
            placeholder="C:/projects/service"
            :aria-label="`源码目录 ${index + 1}`"
          /><button
            class="icon-button danger-button"
            :aria-label="`移除源码目录 ${index + 1}`"
            @click="code.roots.splice(index, 1)"
          >
            <AppIcon name="delete" :size="16" />
          </button>
        </div>
        <el-button
          class="add-row-button"
          @click="code.roots.push({ service: '', root_path: '' })"
          ><AppIcon name="plus" :size="15" />添加源码目录</el-button
        >
        <div class="settings-save">
          <span
            ><span
              class="status-dot"
              :class="code.enabled ? 'dot-green' : 'dot-muted'"
            ></span
            >{{ code.enabled ? "源码查找已开启" : "源码查找已关闭" }}</span
          ><el-button
            type="primary"
            :loading="saving === 'code'"
            @click="saveCode"
            >保存源码配置</el-button
          >
        </div>
      </div>
    </section>
    <section v-else-if="tab === 'mail'" class="panel settings-panel">
      <div class="panel-heading">
        <div>
          <h2>通知邮箱</h2>
          <p>分析成功后，将报告发送到对应项目的收件邮箱</p>
        </div>
        <AppIcon name="alerts" :size="20" />
      </div>
      <div v-if="busy.mail" class="skeleton-pad">
        <el-skeleton :rows="5" animated />
      </div>
      <FeedbackState
        v-else-if="!loaded.mail"
        title="配置读取失败"
        :description="errors.mail"
        error
        @retry="loadMail"
      />
      <div v-else class="settings-form">
        <el-alert
          v-if="errors.mail"
          :title="errors.mail"
          type="error"
          :closable="false"
          show-icon
        />
        <div class="settings-explainer">
          <AppIcon name="info" :size="22" />
          <p>
            每个项目配置一个收件邮箱。邮件发送使用后端已配置的 SMTP
            账号；没有配置收件人的项目不发送分析邮件。
          </p>
        </div>
        <div class="editable-header">
          <span>项目名称</span><span>收件邮箱</span><span></span>
        </div>
        <div v-for="(row, index) in mail" :key="index" class="editable-row">
          <el-input
            v-model="row.project"
            placeholder="项目名称"
            :aria-label="`邮箱项目 ${index + 1}`"
          /><el-input
            v-model="row.address"
            placeholder="ops@example.com"
            :aria-label="`收件邮箱 ${index + 1}`"
          /><button
            class="icon-button danger-button"
            :aria-label="`移除项目邮箱 ${index + 1}`"
            @click="mail.splice(index, 1)"
          >
            <AppIcon name="delete" :size="16" />
          </button>
        </div>
        <el-button
          class="add-row-button"
          @click="mail.push({ project: '', address: '' })"
          ><AppIcon name="plus" :size="15" />添加项目邮箱</el-button
        >
        <div class="settings-save">
          <span
            ><AppIcon
              name="info"
              :size="14"
            />未保存的修改不会影响现有通知</span
          ><el-button
            type="primary"
            :loading="saving === 'mail'"
            @click="saveMail"
            >保存邮箱配置</el-button
          >
        </div>
      </div>
    </section>
    <GrafanaSettingsPanel
      v-show="tab === 'grafana'"
      @dirty-change="grafanaDirty = $event"
    />
  </div>
</template>
