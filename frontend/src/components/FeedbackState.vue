<script setup lang="ts">
import AppIcon from "./AppIcon.vue";
defineProps<{ title: string; description?: string; error?: boolean }>();
defineEmits<{ retry: [] }>();
</script>
<template>
  <div
    class="feedback-state"
    :class="{ 'is-error': error }"
    :role="error ? 'alert' : 'status'"
  >
    <span class="feedback-icon"
      ><AppIcon :name="error ? 'connection' : 'logs'" :size="28"
    /></span>
    <h3>{{ title }}</h3>
    <p v-if="description">{{ description }}</p>
    <el-button v-if="error" @click="$emit('retry')">重新加载</el-button><slot />
  </div>
</template>
