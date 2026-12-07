<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import AppIcon from "./components/AppIcon.vue";
import { workspace, refreshOverview, refreshHealth } from "./state";
const route = useRoute(),
  router = useRouter();
const mobileMenu = ref(false);
const projects = computed(() => workspace.overview?.items || []);
const selected = computed({
  get: () => String(route.query.project || ""),
  set: (project) => {
    void router.push({
      query: { ...route.query, project: project || undefined },
    });
  },
});
const nav = [
  { path: "/overview", name: "overview", label: "项目总览" },
  { path: "/logs", name: "logs", label: "日志检索" },
  { path: "/analysis", name: "analysis", label: "AI 故障分析" },
  { path: "/alerts", name: "alerts", label: "告警记录" },
  { path: "/repairs", name: "repairs", label: "修复任务" },
];
function refresh() {
  workspace.refreshKey++;
  void refreshOverview();
  void refreshHealth();
}
let heartbeat: ReturnType<typeof setInterval> | undefined;
onMounted(() => {
  void refreshOverview();
  void refreshHealth();
  heartbeat = setInterval(refreshHealth, 30000);
});
onUnmounted(() => clearInterval(heartbeat));
</script>
<template>
  <div class="app-shell">
    <div
      v-if="mobileMenu"
      class="sidebar-scrim"
      @click="mobileMenu = false"
    ></div>
    <aside class="sidebar" :class="{ 'is-open': mobileMenu }">
      <router-link to="/overview" class="brand" @click="mobileMenu = false"
        ><span class="brand-mark"><i></i><i></i><i></i><i></i></span
        ><span
          ><strong>日志观测台</strong><small>MONITORING WORKSPACE</small></span
        ></router-link
      >
      <div class="workspace-label">
        <span class="workspace-avatar">M</span
        ><span>Monitoring System<small>集中日志工作空间</small></span
        ><AppIcon name="select" :size="15" />
      </div>
      <div class="nav-caption">工作台 <span>WORKSPACE</span></div>
      <nav aria-label="主导航">
        <router-link
          v-for="item in nav"
          :key="item.name"
          :to="{
            path: item.path,
            query: selected ? { project: selected } : {},
          }"
          class="nav-item"
          :class="{ active: route.name === item.name }"
          @click="mobileMenu = false"
          ><AppIcon :name="item.name" /><span>{{ item.label }}</span
          ><span v-if="item.name === 'analysis'" class="nav-ai">AI</span
          ><span v-if="route.name === item.name" class="nav-indicator"></span
        ></router-link>
      </nav>
      <div class="nav-caption project-caption">
        已接入项目
        <span>{{ projects.length.toString().padStart(2, "0") }}</span>
      </div>
      <div class="sidebar-projects">
        <router-link
          v-for="project in projects"
          :key="project.project"
          :to="{ path: '/logs', query: { project: project.project } }"
          class="project-link"
          :title="project.project"
          @click="mobileMenu = false"
          ><span
            class="status-dot"
            :class="
              project.error_count
                ? 'dot-red'
                : project.warn_count
                  ? 'dot-amber'
                  : 'dot-green'
            "
          ></span
          ><span>{{ project.project }}</span
          ><AppIcon name="right" :size="12"
        /></router-link>
        <p v-if="!projects.length" class="sidebar-hint">
          {{ workspace.loading ? "正在读取项目…" : "项目将在日志接入后显示" }}
        </p>
      </div>
      <div class="sidebar-bottom">
        <div class="sidebar-note">
          <span class="eyebrow">从日志到线索</span>
          <p>让异常更早被看见，<br />让排障有据可循。</p>
          <span class="note-decoration">⌁</span>
        </div>
        <router-link
          :to="{
            path: '/settings',
            query: selected ? { project: selected } : {},
          }"
          class="nav-item"
          :class="{ active: route.name === 'settings' }"
          @click="mobileMenu = false"
          ><AppIcon name="settings" /><span>系统设置</span></router-link
        >
        <div class="sidebar-version">
          <span
            class="status-dot"
            :class="workspace.online ? 'dot-green' : 'dot-muted'"
          ></span
          >独立前端 · v1.0<span>Vue / FastAPI</span>
        </div>
      </div>
    </aside>
    <div class="main-shell">
      <header class="topbar">
        <div class="breadcrumb">
          <button
            class="icon-button mobile-toggle"
            aria-label="展开导航"
            @click="mobileMenu = !mobileMenu"
          >
            <AppIcon name="menu" /></button
          ><span>{{ route.meta.section }}</span
          ><AppIcon name="right" :size="12" /><strong>{{
            route.meta.title
          }}</strong>
        </div>
        <div class="topbar-actions">
          <el-select
            v-model="selected"
            class="project-select"
            placeholder="全部项目"
            aria-label="当前项目"
            filterable
            clearable
            ><el-option label="全部项目" value="" /><el-option
              v-for="project in projects"
              :key="project.project"
              :label="project.project"
              :value="project.project" /><el-option
              v-if="selected && !projects.some((p) => p.project === selected)"
              :label="selected"
              :value="selected" /></el-select
          ><span
            class="api-health"
            :class="{ offline: workspace.online === false }"
            ><span
              class="status-dot"
              :class="
                workspace.online === null
                  ? 'dot-muted'
                  : workspace.online
                    ? 'dot-green'
                    : 'dot-red'
              "
            ></span
            >{{
              workspace.online === null
                ? "检测中"
                : workspace.online
                  ? "API 在线"
                  : "API 不可用"
            }}</span
          ><button
            class="icon-button"
            aria-label="刷新当前页面数据"
            title="刷新当前页面数据"
            @click="refresh"
          >
            <AppIcon
              name="refresh"
              :class="{ spinning: workspace.loading }"
            /></button
          ><span class="topbar-divider"></span
          ><span class="user-avatar" title="本地运维工作台">OP</span>
        </div>
      </header>
      <main class="page-content"><router-view /></main>
      <footer class="app-footer">
        <span>MONITORING SYSTEM <i> / </i> 日志 · 告警 · 智能分析</span
        ><span>数据来自已连接的日志服务</span>
      </footer>
    </div>
  </div>
</template>
