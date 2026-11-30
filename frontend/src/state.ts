import { reactive, shallowRef } from "vue";
import { api } from "./api/client";
import type { LogQuery, Overview } from "./api/types";

export const workspace = reactive({
  online: null as boolean | null,
  overview: null as Overview | null,
  overviewError: "",
  loading: false,
  window: "15m",
  updatedAt: "",
  refreshKey: 0,
});
export const analysisDraft = shallowRef<{
  project: string;
  text: string;
  query?: LogQuery;
} | null>(null);
let overviewSequence = 0;

export async function refreshOverview(): Promise<void> {
  const sequence = ++overviewSequence;
  workspace.loading = true;
  try {
    const result = await api.overview(workspace.window);
    if (sequence !== overviewSequence) return;
    workspace.overview = result;
    workspace.overviewError = "";
    workspace.updatedAt = new Date().toISOString();
  } catch (error) {
    if (sequence === overviewSequence)
      workspace.overviewError = (error as Error).message;
  } finally {
    if (sequence === overviewSequence) workspace.loading = false;
  }
}

export async function refreshHealth(): Promise<void> {
  try {
    workspace.online = (await api.health()).status === "ok";
  } catch {
    workspace.online = false;
  }
}
