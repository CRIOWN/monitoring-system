import { createRouter, createWebHistory } from "vue-router";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", redirect: "/overview" },
    {
      path: "/overview",
      name: "overview",
      component: () => import("./views/OverviewView.vue"),
      meta: { title: "项目总览", section: "工作空间" },
    },
    {
      path: "/logs",
      name: "logs",
      component: () => import("./views/LogsView.vue"),
      meta: { title: "日志检索", section: "探索与分析" },
    },
    {
      path: "/analysis",
      name: "analysis",
      component: () => import("./views/AnalysisView.vue"),
      meta: { title: "AI 故障分析", section: "探索与分析" },
    },
    {
      path: "/alerts",
      name: "alerts",
      component: () => import("./views/AlertsView.vue"),
      meta: { title: "告警记录", section: "探索与分析" },
    },
    {
      path: "/settings",
      name: "settings",
      component: () => import("./views/SettingsView.vue"),
      meta: { title: "系统设置", section: "工作空间" },
    },
    { path: '/repairs', name: 'repairs', component: () => import('./views/RepairsView.vue'), meta: { title: '修复任务', section: '探索与分析' } },
    { path: "/:pathMatch(.*)*", redirect: "/overview" },
  ],
  scrollBehavior: () => ({ top: 0 }),
});
router.afterEach((to) => {
  document.title = `${String(to.meta.title || "工作台")} · 日志观测台`;
});
