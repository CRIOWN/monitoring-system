<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { api } from '../api/client';
import type { GitCredential } from '../api/types';
import { dateText } from '../lib/logs';
import AppIcon from './AppIcon.vue';
import FeedbackState from './FeedbackState.vue';
const emit = defineEmits<{ dirty: [value: boolean]; changed: [] }>();
const items = ref<GitCredential[]>([]), loading = ref(false), loaded = ref(false), saving = ref(false), error = ref('');
const form = reactive({ name: '', repository: '', username: '', password: '' });
watch(() => [form.name, form.repository, form.username, form.password], values => emit('dirty', values.some(Boolean)));
let alive = true;
onUnmounted(() => { alive = false; form.password = ''; emit('dirty', false); });
async function load() {
  loading.value = true; error.value = '';
  try { const result = await api.credentials(); if (alive) { items.value = result.items; loaded.value = true; } }
  catch (e) { if (alive) error.value = (e as Error).message; }
  finally { if (alive) loading.value = false; }
}
onMounted(load);
async function create() {
  if (saving.value) return;
  error.value = ''; saving.value = true;
  try {
    if (!form.name.trim() || !form.repository.trim() || !form.username.trim() || !form.password) throw new Error('请完整填写凭据名称、仓库地址、用户名和密码/访问令牌。');
    const created = await api.createCredential({ ...form });
    form.password = '';
    if (!alive) return;
    items.value.unshift(created); Object.assign(form, { name: '', repository: '', username: '', password: '' });
    ElMessage.success('凭据已加密保存，保存后只能删除重建。'); emit('changed');
  } catch (e) { if (alive) error.value = (e as Error).message; }
  finally { if (alive) saving.value = false; }
}
async function remove(item: GitCredential) {
  try { await ElMessageBox.confirm(`删除“${item.name}”后不可在页面恢复。${item.projects?.length ? '引用项目：' + item.projects.join('、') + '，后续 Git 操作将停止。' : '需要更换时请重新创建凭据。'}`, '删除 Git 凭据', { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }); }
  catch { return; }
  try { await api.deleteCredential(item.id); if (alive) { items.value = items.value.filter(row => row.id !== item.id); emit('changed'); ElMessage.success('凭据已删除。'); } }
  catch (e) { if (alive) ElMessage.error((e as Error).message); }
}
</script>
<template>
  <section class="panel settings-panel credentials-panel">
    <div class="panel-heading"><div><h2>Git 凭据</h2><p>为私有仓库配置登录身份，项目通过凭据名称引用</p></div><span class="badge badge-neutral">加密保存 · 只删不改</span></div>
    <div v-if="loading && !loaded" class="skeleton-pad"><el-skeleton :rows="5" animated /></div>
    <FeedbackState v-else-if="!loaded" title="凭据读取失败" :description="error" error @retry="load" />
    <div v-else>
      <div class="credential-list"><div v-if="!items.length" class="management-empty"><AppIcon name="connection" :size="24" /><h3>尚未配置 Git 登录凭据</h3><p>在下方新增，随后在自动修复项目中绑定。</p></div>
        <article v-for="item in items" :key="item.id" class="credential-card"><div class="management-card-top"><div><h3>{{ item.name }}</h3><p>{{ item.username }}</p></div><span class="badge badge-green">已加密</span></div><p class="management-path">{{ item.repository }}</p><div class="management-card-foot"><small>{{ dateText(new Date(item.created_at * 1000).toISOString()) }} · {{ item.projects?.length ? item.projects.length + ' 个项目引用' : '尚未绑定项目' }}</small><el-button type="danger" text @click="remove(item)"><AppIcon name="delete" />删除</el-button></div></article>
      </div>
      <form class="settings-form management-create" @submit.prevent="create"><h3>新增登录凭据</h3><p class="field-note">保存后不提供查看、编辑或更新入口。密码变更时，删除旧凭据再重新创建。</p>
        <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
        <label class="form-label">凭据名称</label><el-input v-model="form.name" :disabled="saving" placeholder="例如：订单服务修复账号" aria-label="Git 凭据名称" autocomplete="off" />
        <label class="form-label">绑定仓库地址（HTTPS）</label><el-input v-model="form.repository" :disabled="saving" placeholder="https://git.example.com/team/project.git" aria-label="凭据绑定仓库" autocomplete="off" />
        <p class="field-note">凭据只用于这个仓库，不会提供给其他地址。</p>
        <label class="form-label">Git 用户名</label><el-input v-model="form.username" :disabled="saving" aria-label="Git 登录用户名" autocomplete="off" />
        <label class="form-label">密码 / 访问令牌</label><el-input v-model="form.password" :disabled="saving" type="password" aria-label="Git 密码或访问令牌" autocomplete="new-password" />
        <p class="field-note">GitHub 等平台需要访问令牌；支持密码认证的 Git 服务可填写密码。此登录身份与提交署名分开配置。</p>
        <div class="settings-save-row"><span class="field-note">密码不会在列表或接口中回显。</span><el-button native-type="submit" type="primary" :loading="saving"><AppIcon name="check" />加密保存凭据</el-button></div>
      </form>
    </div>
  </section>
</template>
