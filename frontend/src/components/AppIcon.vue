<script setup lang="ts">
import { computed } from "vue";
import {
  DataBoard,
  Document,
  MagicStick,
  Bell,
  Setting,
  ArrowRight,
  ArrowLeft,
  Refresh,
  Search,
  Download,
  CopyDocument,
  Close,
  Plus,
  Delete,
  Connection,
  Folder,
  Timer,
  Warning,
  CircleCheck,
  InfoFilled,
  Monitor,
  Menu,
  TopRight,
  Select,
  View,
  Filter,
  Link,
} from "@element-plus/icons-vue";
const props = withDefaults(defineProps<{ name: string; size?: number }>(), {
  size: 18,
});
const icons: Record<string, unknown> = {
  overview: DataBoard,
  logs: Document,
  analysis: MagicStick,
  alerts: Bell,
  settings: Setting,
  right: ArrowRight,
  left: ArrowLeft,
  refresh: Refresh,
  search: Search,
  download: Download,
  copy: CopyDocument,
  close: Close,
  plus: Plus,
  delete: Delete,
  connection: Connection,
  folder: Folder,
  clock: Timer,
  warning: Warning,
  check: CircleCheck,
  info: InfoFilled,
  monitor: Monitor,
  menu: Menu,
  external: TopRight,
  select: Select,
  view: View,
  filter: Filter,
  link: Link,
  repairs: Connection,
};
const icon = computed(() => icons[props.name] || Document);
</script>
<template>
  <span
    class="app-icon"
    :style="{ width: size + 'px', height: size + 'px' }"
    aria-hidden="true"
    ><component :is="icon"
  /></span>
</template>
