<script setup lang="ts">
/** 企业侧边导航：分组展示菜单并把所选页面 key 通知根组件。 */
import { computed, h, type Component } from "vue";
import { NIcon, type MenuOption } from "naive-ui";
import {
  BarChart3,
  Database,
  FolderKanban,
  LayoutDashboard,
  Library,
  MessageSquare,
  Network,
  Settings,
} from "@lucide/vue";

const props = defineProps<{
  active: string;
  labels: Record<string, string>;
}>();

const emit = defineEmits<{ select: [section: string] }>();

function icon(component: Component) {
  // Naive UI 的菜单 icon 字段需要返回一个渲染函数。
  return () => h(NIcon, null, { default: () => h(component) });
}

const options = computed<MenuOption[]>(() => [
  {
    key: "group-workspace",
    type: "group",
    label: props.labels.groupWorkspace,
    children: [
      { key: "workspace", label: props.labels.workspace, icon: icon(LayoutDashboard) },
      { key: "knowledge", label: props.labels.knowledge, icon: icon(Library) },
      { key: "documents", label: props.labels.documents, icon: icon(FolderKanban) },
      { key: "assistant", label: props.labels.assistant, icon: icon(MessageSquare) },
      { key: "analysis", label: props.labels.analysis, icon: icon(Network) },
      { key: "retrieval", label: props.labels.retrieval, icon: icon(BarChart3) },
    ],
  },
  {
    key: "group-system",
    type: "group",
    label: props.labels.groupSystem,
    children: [
      { key: "datasources", label: props.labels.datasources, icon: icon(Database) },
      { key: "settings", label: props.labels.settings, icon: icon(Settings) },
    ],
  },
]);
</script>

<template>
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="6" cy="6" r="2.6" />
          <circle cx="18" cy="7.5" r="2.2" />
          <circle cx="12" cy="18" r="2.6" />
          <path d="M8.6 6.6l7.2.7M7 8.5l3.8 7.1M16.9 9.5l-3.5 6.1" />
        </svg>
      </div>
      <div>
        <strong>KnowledgeRAG</strong>
        <span>{{ labels.brandSubtitle }}</span>
      </div>
    </div>

    <n-menu
      class="enterprise-menu"
      :value="active"
      :options="options"
      :indent="20"
      @update:value="emit('select', String($event))"
    />

    <div class="sidebar-foot">
      <span class="status-dot"></span>
      <div>
        <strong>{{ labels.systemReady }}</strong>
        <span>{{ labels.developmentMode }}</span>
      </div>
      <n-tag size="small" :bordered="false" type="success">DEV</n-tag>
    </div>
  </aside>
</template>
