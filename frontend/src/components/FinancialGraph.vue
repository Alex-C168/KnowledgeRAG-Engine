<script setup lang="ts">
/** 知识网络组件：力导向布局、实体搜索定位和邻域聚焦，对齐主流 RAG 图谱浏览体验。 */
import cytoscape, { type Core } from "cytoscape";
import { Maximize2, RefreshCw, ScanSearch } from "@lucide/vue";
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { FinancialEntity, FinancialGraph } from "../types/api";

const props = defineProps<{
  graph: FinancialGraph;
  selectedId?: string | null;
  emptyMessage?: string;
  resetLabel?: string;
  includeDocuments?: boolean;
}>();

const emit = defineEmits<{
  select: [node: FinancialEntity];
  reset: [];
}>();
const container = ref<HTMLDivElement | null>(null);
const searchNodeId = ref<string | null>(null);
let cy: Core | null = null;

const colors: Record<string, string> = {
  Company: "#0e7c6b",
  Person: "#2f5cc5",
  Product: "#b26205",
  Industry: "#6d4ac9",
  Document: "#94a3b8",
  Event: "#a23b3b",
};

const businessGraph = computed(() => {
  // 普通模式隐藏证据文档；文档关联和证据链模式显式展示 MENTIONS 边。
  const candidates = props.graph.nodes.filter((node) => props.includeDocuments || node.type !== "Document");
  const candidateIds = new Set(candidates.map((node) => node.id));
  const edges = props.graph.edges.filter((edge) => (props.includeDocuments || edge.type !== "MENTIONS") && candidateIds.has(edge.source) && candidateIds.has(edge.target));
  const connectedIds = new Set(edges.flatMap((edge) => [edge.source, edge.target]));
  return {
    nodes: props.includeDocuments ? candidates : candidates.filter((node) => connectedIds.has(node.id)),
    edges,
  };
});

const nodeById = computed(() => new Map(props.graph.nodes.map((node) => [node.id, node])));

const degreeById = computed(() => {
  /** 连接度用于节点尺寸：枢纽实体在图中天然更大，接近 Neo4j Bloom / LightRAG 的视觉层级。 */
  const degree = new Map<string, number>();
  for (const edge of businessGraph.value.edges) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }
  return degree;
});

const nodeOptions = computed(() => businessGraph.value.nodes
  .map((node) => ({ label: node.name, value: node.id, type: node.type }))
  .sort((left, right) => (degreeById.value.get(right.value) ?? 0) - (degreeById.value.get(left.value) ?? 0)));

// 大图默认隐藏边标签，聚焦邻域时才显示，避免连线文字互相遮挡。
const showAllEdgeLabels = computed(() => businessGraph.value.edges.length <= 36);

function highlightNode(id: string, center = false) {
  /** 聚焦指定实体：淡化其余元素，高亮邻域，可选居中。 */
  if (!cy) return;
  const target = cy.getElementById(id);
  if (target.empty()) return;
  cy.elements().addClass("faded");
  target.removeClass("faded");
  target.neighborhood().removeClass("faded").addClass("focused");
  if (center) cy.animate({ center: { eles: target }, zoom: 1.1 }, { duration: 320 });
}

function render() {
  /** 重建 Cytoscape 实例、样式、力导向布局和节点交互。 */
  if (!container.value) return;
  const compact = container.value.clientWidth < 560;
  cy?.destroy();
  const graph = businessGraph.value;
  const degree = degreeById.value;
  cy = cytoscape({
    container: container.value,
    elements: [
      ...graph.nodes.map((node) => ({
        data: {
          id: node.id,
          label: node.name,
          type: node.type,
          color: node.risk_level === "high" ? "#d92d20" : colors[node.type] ?? "#475569",
          size: compact ? Math.min(46, 28 + (degree.get(node.id) ?? 0) * 3) : Math.min(64, 36 + (degree.get(node.id) ?? 0) * 4),
        },
      })),
      ...graph.edges.map((edge) => ({
        data: {
          id: edge.id,
          source: edge.source,
          target: edge.target,
          label: edge.weight != null ? `${edge.label} ${edge.weight}%` : edge.label,
          type: edge.type,
        },
      })),
    ],
    style: [
      {
        selector: "node",
        style: {
          "background-color": "data(color)",
          "border-color": "#ffffff",
          "border-width": 3,
          label: "data(label)",
          color: "#1f2d3a",
          "font-size": compact ? 9 : 11,
          "font-weight": 600,
          "text-wrap": "ellipsis",
          "text-max-width": compact ? "90px" : "140px",
          "text-valign": "bottom",
          "text-margin-y": 8,
          width: "data(size)",
          height: "data(size)",
          "overlay-opacity": 0,
        },
      },
      { selector: "node:selected", style: { "border-color": "#0e7c6b", "border-width": 4 } },
      {
        selector: "edge",
        style: {
          width: 1.6,
          "line-color": "#b7c3d1",
          "target-arrow-color": "#9aa9ba",
          "target-arrow-shape": "triangle",
          "curve-style": "bezier",
          label: showAllEdgeLabels.value ? "data(label)" : "",
          "font-size": 9,
          color: "#56697b",
          "text-background-color": "#ffffff",
          "text-background-opacity": 0.96,
          "text-background-padding": "3px",
          "text-rotation": "autorotate",
        },
      },
      { selector: ".faded", style: { opacity: 0.15 } },
      { selector: ".focused", style: { opacity: 1, "line-color": "#0e7c6b", "target-arrow-color": "#0e7c6b", width: 2.6, label: "data(label)" } },
    ],
    layout: { name: "cose", animate: false, fit: true, padding: 46, nodeRepulsion: () => 10500, idealEdgeLength: () => 145 },
    minZoom: 0.25,
    maxZoom: 2.5,
  });
  cy.on("tap", "node", (event) => {
    const selected = nodeById.value.get(String(event.target.id()));
    if (!selected) return;
    highlightNode(String(event.target.id()));
    emit("select", selected);
  });
  cy.on("tap", (event) => {
    if (event.target === cy) cy?.elements().removeClass("faded focused");
  });
}

function fit() {
  /** 缩放画布，使所有当前元素进入可视区域。 */
  cy?.fit(undefined, 42);
}

function relayout() {
  /** 重新运行动画力导向布局。 */
  cy?.layout({ name: "cose", animate: true, animationDuration: 500, fit: true, padding: 46, nodeRepulsion: () => 10500, idealEdgeLength: () => 145 }).run();
}

function resetGraph() {
  /** 清除聚焦效果；知识搜索页同时恢复完整知识图谱。 */
  cy?.elements().removeClass("faded focused");
  searchNodeId.value = null;
  emit("reset");
  nextTick(relayout);
}

function locateNode(id: string | null) {
  /** 搜索或列表定位实体：聚焦邻域并平滑居中。 */
  if (!id) return;
  searchNodeId.value = id;
  highlightNode(id, true);
  const selected = nodeById.value.get(id);
  if (selected) emit("select", selected);
}

function fullscreen() {
  /** 请求浏览器把图谱容器切换为全屏。 */
  container.value?.parentElement?.requestFullscreen?.();
}

watch(() => props.graph, () => nextTick(render), { deep: true });
watch(() => props.selectedId, (id) => {
  // 实体详情或快速列表变更时，图谱联动聚焦同一实体。
  if (id && nodeById.value.has(id)) locateNode(id);
});
onMounted(render);
onBeforeUnmount(() => {
  cy?.destroy();
});
</script>

<template>
  <div class="graph-shell">
    <div class="graph-tools">
      <div class="graph-summary">
        <div class="graph-legend"><span><i class="legend-company"></i>实体</span><span><i class="legend-person"></i>人物</span><span><i class="legend-document"></i>文档</span></div>
      </div>
      <div class="graph-actions">
        <n-select
          v-model:value="searchNodeId"
          class="graph-search"
          size="small"
          filterable
          clearable
          placeholder="搜索实体定位"
          :options="nodeOptions"
          :consistent-menu-width="false"
          @update:value="locateNode"
        />
        <button type="button" :title="resetLabel ?? '重新布局'" @click="resetGraph"><RefreshCw :size="16" /></button>
        <button type="button" title="适应画布" @click="fit"><ScanSearch :size="16" /></button>
        <button type="button" title="全屏" @click="fullscreen"><Maximize2 :size="16" /></button>
      </div>
    </div>
    <div v-if="businessGraph.nodes.length" ref="container" class="cytoscape-canvas"></div>
    <div v-else class="graph-empty">{{ emptyMessage ?? "当前还没有可展示的知识关系。请上传包含实体、引用或依赖信息的文档。" }}</div>
  </div>
</template>
