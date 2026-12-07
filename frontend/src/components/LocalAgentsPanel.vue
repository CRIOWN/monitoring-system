<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api } from '../api/client';
import type { AgentProfile, LocalAgent } from '../api/types';
import { agentKinds, agentPayload, agentStatus } from '../lib/agents';
import { dateText } from '../lib/logs';
import AppIcon from './AppIcon.vue';
import FeedbackState from './FeedbackState.vue';
const emit = defineEmits<{ dirty: [value: boolean]; changed: [] }>();
const items = ref<LocalAgent[]>([]), loading = ref(false), loaded = ref(false), error = ref(''), busy = ref(''), defaultId = ref('');
const fresh = (): AgentProfile => ({ id: '', name: '', kind: 'codex', program: '', model: '', args: [], enabled: true });
const form = reactive(fresh()), extra = ref(''), baseline = ref('');
watch(() => form.kind, kind => { if (kind === 'zcode') form.model = ''; if (kind !== 'custom') extra.value = ''; });
const snapshot = () => JSON.stringify([form, extra.value]);
const dirty = computed(() => snapshot() !== baseline.value);
watch(dirty, value => emit('dirty', value));
function reset() { Object.assign(form, fresh()); extra.value = ''; baseline.value = snapshot(); }
reset();
let alive = true;
onUnmounted(() => { alive = false; emit('dirty', false); });
async function load() {
  loading.value = true; error.value = '';
  try { const data = await api.localAgents(); if (alive) { items.value = data.items; defaultId.value = data.default_id; loaded.value = true; } }
  catch (e) { if (alive) error.value = (e as Error).message; }
  finally { if (alive) loading.value = false; }
}
onMounted(load);
async function discover() {
  busy.value = 'discover'; error.value = '';
  try { const result = await api.discoverAgents(); if (alive) { await load(); emit('changed'); ElMessage.success(`发现并登记 ${result.items.length} 个新入口，请继续检测和隔离试跑。`); } }
  catch (e) { if (alive) error.value = (e as Error).message; }
  finally { if (alive) busy.value = ''; }
}
async function edit(item: LocalAgent) {
  if (dirty.value) { try { await ElMessageBox.confirm('切换配置会放弃尚未保存的编辑。', '编辑 Agent', { confirmButtonText: '切换', cancelButtonText: '继续编辑' }); } catch { return; } }
  Object.assign(form, agentPayload(item)); extra.value = item.args.join('\n'); baseline.value = snapshot();
}
async function save() {
  if (busy.value) return;
  error.value = ''; busy.value = 'save';
  try {
    if (!form.name.trim() || !form.program.trim()) throw new Error('请填写名称和程序绝对路径。');
    const body = agentPayload({ ...form, args: extra.value.split(/\r?\n/).map(v => v.trim()).filter(Boolean) });
    const result = await api.saveAgent(body);
    if (!alive) return;
    items.value = [...items.value.filter(v => v.id !== result.id), result]; reset(); emit('changed');
    ElMessage.success('Agent 配置已保存，请检测并完成隔离试跑。');
  } catch (e) { if (alive) error.value = (e as Error).message; }
  finally { if (alive) busy.value = ''; }
}
async function action(item: LocalAgent, operation: 'check' | 'smoke' | 'default') {
  if (busy.value) return;
  if (operation === 'smoke') {
    try { await ElMessageBox.confirm('将调用该 Agent，在生成的隔离样例目录写入测试文件，用于验证登录和编辑能力。可能消耗对应模型额度，不会访问业务仓库。', '隔离试跑', { confirmButtonText: '开始试跑', cancelButtonText: '取消' }); } catch { return; }
  }
  busy.value = item.id + operation; error.value = '';
  try {
    const result = await api.agentAction(item.id, operation); if (!alive) return;
    items.value = items.value.map(v => v.id === item.id ? result : v);
    if (operation === 'default') { defaultId.value = item.id; await load(); }
    emit('changed');
    result.status === 'needs_setup' ? ElMessage.warning(result.last_error || '需要完成本机配置。') : ElMessage.success(operation === 'default' ? '默认 Agent 已设置。' : '检查完成。');
  } catch (e) { if (alive) error.value = (e as Error).message; }
  finally { if (alive) busy.value = ''; }
}
async function remove(item: LocalAgent) {
  try { await ElMessageBox.confirm(`删除“${item.name}”后，引用它的未执行任务会进入待确认状态。`, '删除本地 Agent', { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }); } catch { return; }
  try { await api.deleteAgent(item.id); if (alive) { items.value = items.value.filter(v => v.id !== item.id); if (form.id === item.id) reset(); emit('changed'); ElMessage.success('Agent 已删除。'); } }
  catch (e) { if (alive) ElMessage.error((e as Error).message); }
}
</script>
<template>
  <section class="panel settings-panel local-agents-panel">
    <div class="panel-heading"><div><h2>本地 Agent</h2><p>登记执行器，验证可用性，再按项目选择用于修复的工具</p></div><el-button :loading="busy === 'discover'" :disabled="!!busy" @click="discover"><AppIcon name="search" />扫描本机</el-button></div>
    <div v-if="loading && !loaded" class="skeleton-pad"><el-skeleton :rows="6" animated /></div>
    <FeedbackState v-else-if="!loaded" title="Agent 读取失败" :description="error" error @retry="load" />
    <div v-else>
      <el-alert v-if="defaultId === 'builtin-codex'" title="当前默认：系统 Codex 兼容入口" description="扫描并登记后，可以切换到其他已验证的本地 Agent。" type="info" :closable="false" class="agent-default-notice" />
      <el-alert v-else-if="!items.some(v => v.id === defaultId)" title="全局默认 Agent 已删除，请重新选择。" type="warning" :closable="false" class="agent-default-notice" />
      <div class="agent-list"><div v-if="!items.length" class="management-empty"><AppIcon name="connection" :size="24" /><h3>登记你的本地编码工具</h3><p>支持 Codex、Cursor、ZCode、Claude Code、OpenCode 及自定义 CLI。</p></div>
        <article v-for="item in items" :key="item.id" class="agent-card"><div class="management-card-top"><div><h3>{{ item.name }} <span v-if="item.id === defaultId" class="badge badge-neutral">全局默认</span></h3><p>{{ agentKinds[item.kind] }} · {{ item.version || '版本未检测' }}</p></div><span class="badge" :class="item.status === 'verified' && item.enabled ? 'badge-green' : 'badge-neutral'">{{ item.enabled ? agentStatus(item.status) : '已停用' }}</span></div><p class="management-path">{{ item.program }}</p><p v-if="item.last_error" class="agent-diagnostic">{{ item.last_error }}</p><small v-if="item.checked_at" class="field-note">最近检查 {{ dateText(new Date(item.checked_at * 1000).toISOString()) }}</small>
          <div class="agent-card-actions"><el-button :loading="busy === item.id + 'check'" :disabled="!!busy" @click="action(item, 'check')">检测程序</el-button><el-button :loading="busy === item.id + 'smoke'" :disabled="!!busy" @click="action(item, 'smoke')">隔离试跑</el-button><el-button :disabled="!!busy || !item.enabled || item.status !== 'verified' || item.id === defaultId" @click="action(item, 'default')">设为默认</el-button><el-button text :disabled="!!busy" @click="edit(item)">编辑</el-button><el-button text type="danger" :disabled="!!busy" @click="remove(item)">删除</el-button></div>
        </article>
      </div>
      <form class="settings-form management-create" @submit.prevent="save"><div class="management-card-top"><h3>{{ form.id ? '编辑 Agent' : '新增本地 Agent' }}</h3><el-button v-if="form.id" text @click="reset">取消编辑</el-button></div>
        <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
        <div class="settings-field-row"><div><label class="form-label">显示名称</label><el-input v-model="form.name" aria-label="Agent 名称" /></div><div><label class="form-label">类型</label><el-select v-model="form.kind" aria-label="Agent 类型"><el-option v-for="(label, kind) in agentKinds" :key="kind" :label="label" :value="kind" /></el-select></div></div>
        <label class="form-label">程序绝对路径</label><el-input v-model="form.program" placeholder="扫描发现，或手动填写本机 CLI 程序路径" aria-label="Agent 程序路径" />
        <p class="field-note">选择 CLI 可执行文件或脚本入口；仅安装图形编辑器不代表支持后台运行。</p>
        <div class="settings-field-row"><div><label class="form-label">模型（可选）</label><el-input v-model="form.model" :disabled="form.kind === 'zcode'" :placeholder="form.kind === 'zcode' ? '在 ZCode 自身配置中选择模型' : '留空使用 Agent 自身配置'" aria-label="Agent 模型" /></div><div><label class="form-label">状态</label><el-switch v-model="form.enabled" active-text="启用" inactive-text="停用" /></div></div>
        <label class="form-label">自定义 CLI 参数（每行一个独立参数）</label><el-input v-model="extra" :disabled="form.kind !== 'custom'" type="textarea" :rows="3" aria-label="Agent 附加参数" /><p class="field-note">内置适配器使用固定权限参数。受信任的自定义 CLI 可使用 {prompt_file} 和 {workspace}，不填写密钥；参数不通过 shell 拼接。</p>
        <div class="settings-save-row"><span class="field-note">新增或修改配置后，需要重新验证。</span><el-button native-type="submit" type="primary" :loading="busy === 'save'" :disabled="!!busy"><AppIcon name="check" />保存 Agent</el-button></div>
      </form>
    </div>
  </section>
</template>
