<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api } from '../api/client';
import type { RepairProject, GitCredential, LocalAgent } from '../api/types';
import { agentStatus } from '../lib/agents';
import { formatCommands, parseCommands } from '../lib/repairs';
import { workspace } from '../state';
import AppIcon from './AppIcon.vue';
import FeedbackState from './FeedbackState.vue';
const emit = defineEmits<{ dirty: [value: boolean] }>();
const props = defineProps<{ managementRevision?: number }>();
const credentials = ref<GitCredential[]>([]), agents = ref<LocalAgent[]>([]);
const route = useRoute();
const projects = ref<RepairProject[]>([]), selected = ref(''), locked = ref(false), loaded = ref(false), loading = ref(false), saving = ref(false), checking = ref(false), error = ref('');
const online = ref(false), checkResult = ref<{ ok: boolean; message: string; base_sha: string } | null>(null);
const empty = (): RepairProject => ({ project: '', enabled: false, repository: '', base_branch: 'main', credential_id: '', agent_id: '', services: [], test_commands: [], allowed_paths: ['src/', 'tests/'], business_rules: [], commit_name: 'Monitoring Repair Bot', commit_email: 'noreply@users.noreply.github.com', timeout_seconds: 900, max_changed_files: 20 });
const form = reactive(empty());
const commands = ref(''), paths = ref('src/\ntests/'), rules = ref(''), services = ref('');
const snapshot = () => JSON.stringify([form, commands.value, paths.value, rules.value, services.value]);
const baseline = ref('');
const dirty = computed(() => loaded.value && snapshot() !== baseline.value);
watch(dirty, value => emit('dirty', value));
const options = computed(() => [...new Set([...projects.value.map(p => p.project), ...(workspace.overview?.items.map(p => p.project) || []), String(route.query.project || '')])].filter(Boolean));
function fill(project: string) {
  const existing = projects.value.find(p => p.project === project);
  Object.assign(form, empty(), existing || { project });
  commands.value = formatCommands(form.test_commands);
  paths.value = form.allowed_paths.join('\n'); rules.value = form.business_rules.join('\n'); services.value = form.services.join('\n');
  selected.value = project; locked.value = !!existing; checkResult.value = null;
  baseline.value = snapshot();
}
async function choose(project: string) {
  if (dirty.value) {
    try { await ElMessageBox.confirm('切换项目会放弃尚未保存的修改。', '切换项目', { type: 'warning', confirmButtonText: '放弃并切换', cancelButtonText: '继续编辑' }); }
    catch { return; }
  }
  fill(project);
}
let live = true;
onUnmounted(() => { live = false; emit('dirty', false); });
async function load() {
  loading.value = true; error.value = '';
  try {
    const result = await api.repairProjects(); if (!live) return;
    projects.value = result.items; online.value = result.worker.online;
    fill(String(route.query.project || '') || projects.value[0]?.project || ''); loaded.value = true;
  } catch (e) { if (live) error.value = (e as Error).message; }
  finally { if (live) loading.value = false; }
}
async function loadBindings() {
  try { const [auth, tools] = await Promise.all([api.credentials(), api.localAgents()]); if (live) { credentials.value = auth.items; agents.value = tools.items; } }
  catch (e) { if (live) error.value = (e as Error).message; }
}
onMounted(() => { void load(); void loadBindings(); });
watch(() => props.managementRevision, loadBindings);
watch(() => route.query.project, value => { if (loaded.value && String(value || '') !== selected.value) void choose(String(value || '')); });
const lines = (value: string) => value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
function payload(): RepairProject {
  if (!form.project.trim()) throw new Error('请填写项目名称，与日志中的 project 标签一致。');
  return { ...form, project: form.project.trim(), repository: form.repository.trim(), base_branch: form.base_branch.trim(), test_commands: parseCommands(commands.value), allowed_paths: lines(paths.value), business_rules: lines(rules.value), services: lines(services.value) };
}
async function save() {
  error.value = ''; saving.value = true;
  try {
    const body = payload(), version = snapshot();
    const saved = await api.saveRepairProject(body); if (!live) return;
    projects.value = [...projects.value.filter(p => p.project !== saved.project), saved];
    if (snapshot() === version) fill(saved.project);
    else baseline.value = version;
    ElMessage.success('该项目的自动修复配置已保存。');
  } catch (e) { if (live) error.value = (e as Error).message; }
  finally { if (live) saving.value = false; }
}
async function check() {
  error.value = ''; checkResult.value = null; checking.value = true;
  try { const result = await api.checkRepairProject(payload()); if (live) checkResult.value = result; }
  catch (e) { if (live) error.value = (e as Error).message; }
  finally { if (live) checking.value = false; }
}
</script>
<template>
  <section class="panel settings-panel repair-settings">
    <div class="panel-heading"><div><h2>自动修复</h2><p>每个项目独立配置代码仓库、基准分支与验证方式</p></div><span class="badge" :class="online ? 'badge-green' : 'badge-neutral'">{{ online ? '修复后台在线' : '修复后台未连接' }}</span></div>
    <div v-if="loading" class="skeleton-pad"><el-skeleton :rows="8" animated /></div>
    <FeedbackState v-else-if="!loaded" title="配置读取失败" :description="error" error @retry="load" />
    <form v-else class="settings-form" @submit.prevent="save">
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
      <div class="repair-project-picker"><el-select :model-value="selected" placeholder="选择项目" aria-label="选择修复项目" @change="choose"><el-option v-for="project in options" :key="project" :label="project" :value="project" /></el-select><el-button @click="choose('')"><AppIcon name="plus" />新增项目</el-button></div>
      <div class="settings-field-row"><div><label class="form-label">项目名称 <span class="required">*</span></label><el-input v-model="form.project" :disabled="locked || saving" placeholder="与日志中的 project 标签一致" aria-label="修复项目名称" /></div><div><label class="form-label">自动修复</label><el-switch v-model="form.enabled" :disabled="saving" active-text="启用" inactive-text="关闭" /></div></div>
      <div class="repair-section-heading"><span>01</span><div><h3>Git 仓库与基准分支</h3><p>每个异常会从该基准分支新建独立修复分支</p></div></div>
      <label class="form-label">仓库地址 <span class="required">*</span></label><el-input v-model="form.repository" :disabled="saving" placeholder="git@github.com:team/project.git 或 HTTPS 地址" aria-label="Git 仓库地址" />
      <p class="field-note">HTTPS 仓库可绑定下方的应用凭据；SSH 使用部署账户的密钥。地址中不填写密码或 Token。</p>
      <label class="form-label">登录凭据</label><el-select v-model="form.credential_id" :disabled="saving" placeholder="使用部署账户的系统认证" aria-label="项目 Git 凭据"><el-option label="使用部署账户的系统认证（SSH / Git 凭据管理器）" value="" /><el-option v-if="form.credential_id && !credentials.some(c => c.id === form.credential_id)" :value="form.credential_id" label="原凭据已删除，请重新选择" disabled /><el-option v-for="credential in credentials" :key="credential.id" :label="credential.name + ' · ' + credential.username" :value="credential.id" /></el-select><p class="field-note">应用凭据需在“Git 凭据”中创建，并与上方 HTTPS 仓库地址一致。</p>
      <div class="settings-field-row"><div><label class="form-label">基准分支 <span class="required">*</span></label><el-input v-model="form.base_branch" :disabled="saving" placeholder="main、develop 或 release/1.0" aria-label="基准分支" /></div><div><label class="form-label">修复分支（系统固定生成）</label><el-input model-value="bugfix/日期-任务编号" disabled aria-label="修复分支规则" /></div></div>
      <label class="form-label">本地 Agent</label><el-select v-model="form.agent_id" :disabled="saving" placeholder="使用全局默认（任务创建时固定）" aria-label="项目修复 Agent"><el-option label="使用全局默认（任务创建时固定）" value="" /><el-option v-if="form.agent_id && !agents.some(a => a.id === form.agent_id)" :value="form.agent_id" label="原 Agent 已删除，请重新选择" disabled /><el-option v-for="agent in agents" :key="agent.id" :label="agent.name + ' · ' + (agent.enabled ? agentStatus(agent.status) : '已停用')" :value="agent.id" :disabled="!agent.enabled || agent.status !== 'verified'" /></el-select><p class="field-note">在“本地 Agent”中登记、检测并完成隔离试跑后，即可选择。</p>
      <div class="settings-field-row"><div><label class="form-label">Git 提交者名称</label><el-input v-model="form.commit_name" :disabled="saving" aria-label="Git 提交者名称" /></div><div><label class="form-label">Git 提交者邮箱</label><el-input v-model="form.commit_email" :disabled="saving" aria-label="Git 提交者邮箱" /></div></div>
      <el-button :loading="checking" :disabled="saving" @click="check"><AppIcon name="connection" />检查仓库与基准分支</el-button>
      <el-alert v-if="checkResult" :title="checkResult.message" :type="checkResult.ok ? 'success' : 'error'" :closable="false" show-icon class="repair-check-result" />
      <div class="repair-section-heading"><span>02</span><div><h3>验证与修改范围</h3><p>必需测试全部通过后，才会提交并推送修复分支</p></div></div>
      <label class="form-label">测试命令 <span class="required">*</span></label><el-input v-model="commands" :disabled="saving" type="textarea" :rows="3" placeholder="mvn test" aria-label="修复测试命令" /><p class="field-note">每行一条命令，按顺序执行。例如 mvn test、npm test、python -m pytest。路径含空格时使用引号，不使用 && 或管道。</p>
      <label class="form-label">允许修改的相对路径</label><el-input v-model="paths" :disabled="saving" type="textarea" :rows="3" aria-label="允许修改路径" /><p class="field-note">每行一个路径，如 src/、tests/、pom.xml。未列出的文件不能自动提交。</p>
      <div class="settings-field-row"><div><label class="form-label">单次任务超时（秒）</label><el-input-number v-model="form.timeout_seconds" :min="30" :max="3600" aria-label="修复任务超时" /></div><div><label class="form-label">最多修改文件数</label><el-input-number v-model="form.max_changed_files" :min="1" :max="100" aria-label="最多修改文件数" /></div></div>
      <div class="repair-section-heading"><span>03</span><div><h3>业务分类与服务范围</h3><p>先识别预期的业务拒绝，再判断是否需要代码修复</p></div></div>
      <label class="form-label">业务拒绝规则</label><el-input v-model="rules" :disabled="saving" type="textarea" :rows="3" placeholder="ORDER_ALREADY_PAID&#10;余额不足" aria-label="业务拒绝规则" /><p class="field-note">每行一个错误码、异常名称或关键词，忽略大小写按字面匹配；命中的日志归为业务拒绝。</p>
      <label class="form-label">限定服务（可选）</label><el-input v-model="services" :disabled="saving" type="textarea" :rows="2" placeholder="留空表示项目下全部服务，每行一个 service 标签值" aria-label="自动修复服务范围" />
      <div class="settings-save-row"><p class="field-note">配置按项目保存；修复后台调用选定的本地 Agent 执行。</p><el-button type="primary" native-type="submit" :loading="saving"><AppIcon name="check" />保存项目配置</el-button></div>
    </form>
  </section>
</template>
