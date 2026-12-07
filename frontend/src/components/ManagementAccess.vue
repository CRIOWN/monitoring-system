<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue';
import { ElMessageBox } from 'element-plus';
import { api } from '../api/client';
import { managementToken, setManagementToken } from '../api/management';
const required = ref(false), error = ref('');
let alive = true;
onUnmounted(() => { alive = false; });
onMounted(async () => { try { const state = await api.managementStatus(); if (alive) required.value = state.token_required; } catch {} });
async function authorize() {
  try {
    const result = await ElMessageBox.prompt('请输入后端配置的管理令牌。验证成功后会刷新页面；令牌仅保留在当前浏览器会话。', '管理授权', { inputType: 'password', confirmButtonText: '验证并进入', cancelButtonText: '取消', inputValidator: v => !!v || '请输入管理令牌' });
    const previous = managementToken();
    setManagementToken(result.value);
    try { await api.credentials(); window.location.reload(); }
    catch (e) { setManagementToken(previous); error.value = (e as Error).message; }
  } catch {}
}
</script>
<template><div v-if="required" class="management-access"><div><strong>管理接口已启用令牌保护</strong><p>{{ error || 'Git 凭据和执行器配置仅向授权管理员开放。' }}</p></div><el-button @click="authorize">输入管理令牌</el-button></div></template>
