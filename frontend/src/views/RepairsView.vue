<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api } from '../api/client';
import type { RepairTask } from '../api/types';
import { classificationLabel, repairLabel, safeBranchUrl } from '../lib/repairs';
import { dateText } from '../lib/logs';
import { workspace } from '../state';
import AppIcon from '../components/AppIcon.vue';
import FeedbackState from '../components/FeedbackState.vue';
import ReportPanel from '../components/ReportPanel.vue';
const route = useRoute(), router = useRouter();
const tasks = ref<RepairTask[]>([]), detail = ref<RepairTask | null>(null), error = ref(''), loading = ref(false), acting = ref(false), online = ref(false), heartbeat = ref<number | null>(null), filter = ref('');
const project = computed(() => String(route.query.project || ''));
const shown = computed(() => tasks.value.filter(t => !filter.value || t.status === filter.value));
const active = computed(() => tasks.value.filter(t => ['queued','preparing','repairing','testing','pushing'].includes(t.status)).length);
const formatTime = (stamp: number) => dateText(new Date(stamp * 1000).toISOString());
let generation = 0, alive = true, poll: ReturnType<typeof setInterval> | undefined;
async function load(silent = false) {
  const ticket = ++generation;
  if (!silent) loading.value = true;
  try {
    const result = await api.repairs({ project: project.value, fingerprint: String(route.query.fingerprint || '') });
    if (!alive || ticket !== generation) return;
    tasks.value = result.items; online.value = result.worker.online; heartbeat.value = result.worker.heartbeat_at; error.value = '';
    const id = detail.value?.id || String(route.query.task || '');
    if (id) {
      const found = result.items.find(t => t.id === id) || await api.repair(id);
      if (alive && ticket === generation) detail.value = found;
    }
  } catch (e) { if (alive && ticket === generation) error.value = (e as Error).message; }
  finally { if (alive && ticket === generation) loading.value = false; }
}
watch(() => [project.value, route.query.fingerprint, workspace.refreshKey], () => { detail.value = null; void load(); }, { immediate: true });
onMounted(() => { poll = setInterval(() => { if (!acting.value && !loading.value) void load(true); }, 5000); });
onUnmounted(() => { alive = false; generation++; clearInterval(poll); });
function openTask(task: RepairTask) { detail.value = task; }
async function action(task: RepairTask, kind: 'retry' | 'cancel') {
  try {
    await ElMessageBox.confirm(kind === 'retry' ? '将按当前项目配置创建一个新的修复任务。' : '取消后，此任务将停止后续执行。', kind === 'retry' ? '重试任务' : '取消任务', { confirmButtonText: '确认', cancelButtonText: '返回', type: 'warning' });
  } catch { return; }
  acting.value = true;
  try {
    const result = await api.repairAction(task.id, kind);
    if (!alive) return;
    detail.value = result; ElMessage.success(kind === 'retry' ? (result.status === 'pushed' ? '远端提交已确认，任务已恢复完成。' : '新任务已进入队列。') : '任务已取消。'); await load(true);
  } catch (e) { if (alive) ElMessage.error((e as Error).message); }
  finally { if (alive) acting.value = false; }
}
</script>
<template>
  <div class="page-heading"><div><div class="eyebrow">AUTOMATED REPAIR</div><h1>修复任务</h1><p>从异常证据到已验证的修复分支，每一步都有记录。</p></div><el-button @click="router.push({ path: '/settings', query: { project: project || undefined, tab: 'repair' } })"><AppIcon name="settings" />项目修复配置</el-button></div>
  <div class="repair-overview">
    <div class="panel"><span class="eyebrow">BACKGROUND WORKER</span><h3><span class="status-dot" :class="online ? 'dot-green' : 'dot-muted'"></span>{{ online ? '修复后台在线' : '等待修复后台' }}</h3><p>{{ heartbeat ? '最近心跳 ' + formatTime(heartbeat) : '启动后台后，排队任务将自动执行' }}</p></div>
    <div class="panel"><span class="eyebrow">IN PROGRESS</span><h3>{{ active }} <small>个任务</small></h3><p>准备、修复、验证与推送中的任务</p></div>
    <div class="panel"><span class="eyebrow">DELIVERED</span><h3>{{ tasks.filter(t => t.status === 'pushed').length }} <small>个分支</small></h3><p>已完成验证并确认远端提交</p></div>
  </div>
  <el-alert v-if="!online" title="修复后台尚未连接，排队任务会被保留。" description="请在部署机器运行 scripts/start-repair-worker.ps1；Linux 使用 python -m log_agent.repair.worker。" type="info" :closable="false" show-icon class="repair-worker-notice" />
  <section class="panel">
    <div class="panel-heading"><div><h2>任务记录 <span class="count-label">{{ shown.length }}</span></h2><p>{{ project || '全部项目' }} · 每 5 秒更新</p></div><div class="repair-toolbar"><el-select v-model="filter" placeholder="全部状态" clearable aria-label="修复任务状态"><el-option v-for="state in ['queued','preparing','repairing','testing','pushing','pushed','failed','needs_review','cancelled']" :key="state" :label="repairLabel(state)" :value="state" /></el-select><el-button :loading="loading" @click="load()"><AppIcon name="refresh" />刷新</el-button></div></div>
    <FeedbackState v-if="error" title="任务读取失败" :description="error" error @retry="load()" />
    <div v-else-if="loading && !tasks.length" class="skeleton-pad"><el-skeleton :rows="5" animated /></div>
    <FeedbackState v-else-if="!shown.length" title="暂无匹配的修复任务" description="在项目设置中配置仓库、基准分支和测试命令并启用后，高置信度代码缺陷将自动进入队列。" />
    <el-table v-else :data="shown" class="repair-table" @row-click="openTask">
      <el-table-column label="异常 / 项目" min-width="250"><template #default="{ row }"><div class="two-line-cell"><strong>{{ row.title }}</strong><small>{{ row.project }} · {{ row.service || '未指定服务' }}</small></div></template></el-table-column>
      <el-table-column label="修复状态" width="125"><template #default="{ row }"><span class="badge" :class="row.status === 'pushed' ? 'badge-green' : ['failed','needs_review'].includes(row.status) ? 'badge-amber' : 'badge-neutral'">{{ repairLabel(row.status) }}</span></template></el-table-column>
      <el-table-column label="基准 → 修复分支" min-width="240"><template #default="{ row }"><div class="two-line-cell"><strong class="mono">{{ row.base_branch }}</strong><small class="mono">{{ row.branch || '领取任务后创建' }}</small></div></template></el-table-column>
      <el-table-column label="更新于" width="175"><template #default="{ row }"><span class="mono timestamp">{{ formatTime(row.updated_at) }}</span></template></el-table-column>
      <el-table-column width="45"><template #default><AppIcon name="right" /></template></el-table-column>
    </el-table>
    <div class="panel-footer"><AppIcon name="info" :size="14" />最多显示最近 100 个任务。测试通过并核对远端提交后才标记为已推送。</div>
  </section>
  <el-drawer :model-value="!!detail" title="修复任务详情" size="min(850px, 96vw)" @close="detail = null">
    <template v-if="detail">
      <div class="repair-detail-heading"><span class="badge" :class="detail.status === 'pushed' ? 'badge-green' : 'badge-neutral'">{{ repairLabel(detail.status) }}</span><h2>{{ detail.title }}</h2><p>{{ detail.project }} · {{ classificationLabel(detail.report.classification) }}</p></div>
      <el-alert v-if="detail.error" :title="detail.error" :type="detail.status === 'needs_review' ? 'warning' : 'error'" :closable="false" show-icon />
      <dl class="repair-facts"><dt>仓库</dt><dd>{{ detail.repository }}</dd><dt>基准分支</dt><dd>{{ detail.base_branch }}</dd><dt>基准提交</dt><dd class="mono">{{ detail.base_sha || '尚未拉取' }}</dd><dt>修复分支</dt><dd>{{ detail.branch || '尚未创建' }}</dd><dt>修复提交</dt><dd class="mono">{{ detail.commit_sha || '尚未提交' }}</dd><dt>创建时间</dt><dd>{{ formatTime(detail.created_at) }}</dd></dl>
      <a v-if="detail.status === 'pushed' && safeBranchUrl(detail.branch_url)" :href="safeBranchUrl(detail.branch_url)" target="_blank" rel="noopener noreferrer" class="repair-branch-link"><AppIcon name="external" />打开修复分支</a>
      <section v-if="detail.files.length" class="repair-detail-section"><h3>变更文件 · {{ detail.files.length }}</h3><ul class="repair-file-list"><li v-for="file in detail.files" :key="file" class="mono">{{ file }}</li></ul></section>
      <section v-if="detail.test_results.length" class="repair-detail-section"><h3>测试结果</h3><div v-for="(test, index) in detail.test_results" :key="index" class="repair-test"><strong><span class="badge" :class="test.exit_code === 0 ? 'badge-green' : 'badge-amber'">{{ test.exit_code === 0 ? '通过' : '未通过' }}</span> {{ test.command.join(' ') }}</strong><pre v-if="test.output">{{ test.output }}</pre></div></section>
      <section v-if="detail.agent_output" class="repair-detail-section"><h3>编码执行结果</h3><div class="repair-test"><pre>{{ detail.agent_output }}</pre></div></section>
      <ReportPanel :report="detail.report" />
      <section v-if="detail.agent_snapshot" class="repair-detail-section"><h3>执行器</h3><p>{{ detail.agent_snapshot.name || detail.agent_snapshot.kind }} · {{ detail.agent_snapshot.version || '版本未记录' }}</p></section>
      <section v-if="detail.commit_message" class="repair-detail-section"><h3>修复提交说明</h3><div class="repair-test"><pre>{{ detail.commit_message }}</pre></div></section>
      <div class="drawer-actions"><el-button v-if="['failed','needs_review','cancelled'].includes(detail.status)" type="primary" :loading="acting" @click="action(detail, 'retry')">{{ detail.status === 'needs_review' && detail.commit_sha ? '核对远端并重试' : '按当前配置重试' }}</el-button><el-button v-if="['queued','preparing','repairing','testing'].includes(detail.status)" :loading="acting" @click="action(detail, 'cancel')">取消任务</el-button><el-button @click="detail = null">关闭</el-button></div>
    </template>
  </el-drawer>
</template>
