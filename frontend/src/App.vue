<script setup lang="ts">
/**
 * 前端根组件：集中管理五个业务页面、全局数据、问答、穿透和数据源交互。
 * 页面组件保持展示职责，所有跨页面刷新和 API 编排在此完成。
 */
import {
  Activity,
  BarChart3,
  Building2,
  CheckCircle2,
  Database,
  FileSearch,
  FileUp,
  FolderKanban,
  Eye,
  Languages,
  Layers3,
  Network,
  Pencil,
  PlugZap,
  Plus,
  Play,
  RefreshCw,
  Search,
  ThumbsDown,
  ThumbsUp,
  Trash2,
} from "@lucide/vue";
import { computed, onMounted, ref } from "vue";
import type { GlobalThemeOverrides, UploadCustomRequestOptions } from "naive-ui";
import { dateZhCN, zhCN } from "naive-ui";
import FinancialGraph from "./components/FinancialGraph.vue";
import Sidebar from "./components/Sidebar.vue";
import SystemSettingsPanel from "./components/SystemSettingsPanel.vue";
import { api } from "./services/api";
import type {
  DashboardSummary,
  DataSourceConfig,
  CustomDataSource,
  CustomDataSourceInput,
  AnswerFeedbackStats,
  RetrievalPreview,
  DocumentRAGResponse,
  DocumentChunkInfo,
  DocumentInfo,
  EvidenceItem,
  FinancialEntity,
  FinancialGraph as FinancialGraphData,
  ManualFinancialRecord,
  PenetrationResponse,
  QAResponse,
  RuntimeDataSourceConfig,
  RuntimeDataSourceConfigUpdate,
  StorageStatus,
  KnowledgeBase,
  KnowledgeBaseInput,
  RetrievalAnalytics,
} from "./types/api";

type Locale = "zh" | "en";
type Section = "workspace" | "knowledge" | "documents" | "assistant" | "analysis" | "retrieval" | "datasources" | "settings";

// 中英文界面文案集中维护，切换语言不会触发后端请求。
const copy = {
  zh: {
    appSubtitle: "智能知识检索、增强生成与图谱分析平台",
    nav: { brandSubtitle: "智能知识引擎", navLabel: "主导航", groupWorkspace: "知识工作区", groupSystem: "系统管理", workspace: "工作台", knowledge: "知识库", documents: "文档中心", assistant: "智能问答", analysis: "知识分析", retrieval: "检索分析", datasources: "数据源", settings: "系统设置", systemReady: "服务已就绪", developmentMode: "本地开发模式" },
    workspace: { title: "工作台", subtitle: "集中查看知识库资产与最近检索活动。", recent: "最近查询", knowledge: "知识库概览", noQueries: "暂无查询记录。", noKnowledge: "暂无知识库。" },
    knowledge: { title: "知识库", subtitle: "按业务主题隔离文档与检索范围。", create: "新建知识库", edit: "编辑", delete: "删除", enter: "进入文档中心", name: "知识库名称", description: "用途说明", documents: "个文档", updated: "更新时间", empty: "暂无知识库", emptyHint: "创建第一个知识库后，即可上传文档、构建知识网络并开始检索问答。", save: "保存" },
    retrieval: { title: "检索分析", subtitle: "文档 RAG 检索原文分块；知识图谱查询读取已抽取实体关系。", total: "查询总数", successful: "成功请求", sourced: "有来源回答", duration: "平均响应", distribution: "检索后端分布", recent: "最近查询", question: "问题", mode: "模式", backend: "检索后端", sources: "来源数", elapsed: "耗时", time: "时间", empty: "暂无真实检索记录。", documentMode: "文档 RAG", graphMode: "知识图谱查询", graphBackend: "确定性知识图谱" },
    refresh: "刷新数据",
    search: { title: "智能问答", subtitle: "按问题选择知识图谱关系查询或基于原文片段的文档问答。", graphMode: "图谱查询", documentMode: "文档问答", graphPlaceholder: "例如：A 公司与 B 公司之间有哪些已确认的关系？", documentPlaceholder: "例如：总结当前知识库中的主要技术依赖。", documentScope: "文档范围", allDocuments: "全部文档", scopeHelp: "未选择时检索当前知识库全部文档；可选择一个或多个文件进行定向或跨文档问答。", run: "运行问答", answer: "回答", trace: "检索轨迹", suggested: "试试这些问题：", empty: "输入实体关系或文档问题开始查询。", required: "请先在输入框中填写需要查询的问题。" },
    resolution: { title: "该实体尚未入图", help: "系统只能回答已接入数据。可先扫描上传文档；没有文档证据时，可在页面录入一条有来源的实体关系。", auto: "从上传文档自动查找", manual: "手动录入真实关系", entity: "目标实体", code: "实体代码（可选）", counterparty: "关联实体", relation: "关系", direction: "关系方向", incoming: "关联实体 → 目标实体", outgoing: "目标实体 → 关联实体", weight: "比例（可选）", source: "来源标题", url: "来源链接（可选）", evidence: "原文证据片段", save: "保存并重新查询", uploadTip: "自动查找只扫描文档中心中已经上传并解析的文件。" },
    penetration: { title: "知识分析", subtitle: "从实体、文档和证据中发现可追溯的知识关联。", target: "目标实体", type: "分析模式", depth: "分析深度", threshold: "关联强度", run: "开始分析", entity: "实体关系分析", document: "文档关联分析", path: "知识路径分析", citation: "证据链分析", similarity: "相似内容分析", summary: "分析摘要", paths: "知识路径" },
    documents: { title: "文档中心", subtitle: "上传并解析知识文档，建立可检索的原文分块与实体关系。", upload: "上传文档", extract: "重新抽取", delete: "删除", chunks: "查看分块", chunkTitle: "解析分块", chunkEmpty: "该文档暂无可检索分块。", name: "文件名称", format: "来源格式", parser: "解析器", size: "大小", empty: "当前知识库尚未上传文档。", knowledgeBase: "所属知识库", hitTest: "命中测试", hitTestHelp: "输入问题，查看当前知识库会命中哪些原文片段及排序。只运行检索链路，不消耗回答模型。", hitTestEmpty: "没有命中任何片段，请换个问法或先上传文档。" },
    datasources: { title: "数据源", subtitle: "集中管理图数据库、向量库和外部金融数据接口。", connections: "可用数据源", connectionHelp: "按类型分组管理；配置表单仅在编辑时打开。", graphGroup: "图数据库", vectorGroup: "向量数据库", apiGroup: "第三方 API", subscriptionGroup: "资讯订阅", neo4j: "Neo4j 图数据库", qdrant: "Qdrant 向量数据库", companyApi: "企业工商/关系数据 API", announcementApi: "公告 REST API", financeRss: "财经新闻 RSS", uri: "连接地址", user: "用户名", password: "密码", apiKey: "API Key", syncSchedule: "同步计划", schedulePlaceholder: "例如：每天 08:00 或 0 8 * * *", rssUrl: "RSS / Atom 地址", configuredSecret: "配置完整", missingSecret: "密钥未配置", addressConfigured: "地址已配置", addressMissing: "地址未配置", connected: "连接正常", failed: "连接失败", edit: "编辑", details: "查看详情", batchSave: "批量保存配置", testAll: "全部测试连通性", testConnection: "测试连接", testing: "正在测试连接…", secretSaved: "密钥已安全保存，留空将保留原值", close: "关闭", noSchedule: "未设置同步计划", save: "保存配置", saved: "数据源配置已保存并生效。", inventory: "已接入数据源", type: "类型", endpoint: "接入地址", schedule: "同步计划", status: "状态", enabled: "已启用", disabled: "未启用", addSource: "新增数据源", sourceName: "名称", delete: "删除", deleted: "数据源已删除。" },
    settings: { title: "系统设置", subtitle: "检查图数据库、向量库和当前运行架构。", storage: "存储连接", architecture: "处理流水线", configured: "已配置", fallback: "开发降级", pipeline: ["文档解析", "实体关系抽取", "实体消歧", "图谱写入", "混合检索", "风险分析"] },
    evidence: { title: "证据链", subtitle: "每条关系均回溯到原始文档片段。", empty: "当前结果暂无证据。" },
    details: { title: "节点详情", empty: "点击图谱节点查看属性。", type: "类型", code: "证券代码", risk: "风险等级", tags: "标签" },
    metrics: { documents: "知识文档", entities: "知识实体", relations: "知识关系", chunks: "知识片段" },
  },
  en: {
    appSubtitle: "Intelligent knowledge retrieval, augmented generation, and graph analytics",
    nav: { brandSubtitle: "Knowledge Engine", navLabel: "Primary navigation", groupWorkspace: "Workspace", groupSystem: "System", workspace: "Dashboard", knowledge: "Knowledge Bases", documents: "Document Center", assistant: "AI Assistant", analysis: "Knowledge Analysis", retrieval: "Retrieval Analytics", datasources: "Data Sources", settings: "Settings", systemReady: "Services ready", developmentMode: "Local development" },
    workspace: { title: "Dashboard", subtitle: "Review knowledge-base assets and recent retrieval activity.", recent: "Recent queries", knowledge: "Knowledge bases", noQueries: "No query records yet.", noKnowledge: "No knowledge bases yet." },
    knowledge: { title: "Knowledge Bases", subtitle: "Isolate documents and retrieval scope by business topic.", create: "New knowledge base", edit: "Edit", delete: "Delete", enter: "Open documents", name: "Name", description: "Description", documents: "documents", updated: "Updated", empty: "No knowledge bases yet", emptyHint: "Create your first knowledge base to upload documents and start grounded Q&A.", save: "Save" },
    retrieval: { title: "Retrieval Analytics", subtitle: "Document RAG retrieves source chunks; knowledge-graph search reads extracted entity relationships.", total: "Queries", successful: "Successful", sourced: "With sources", duration: "Average latency", distribution: "Backend distribution", recent: "Recent queries", question: "Question", mode: "Mode", backend: "Backend", sources: "Sources", elapsed: "Latency", time: "Time", empty: "No real retrieval records yet.", documentMode: "Document RAG", graphMode: "Knowledge-graph search", graphBackend: "Deterministic knowledge graph" },
    refresh: "Refresh",
    search: { title: "AI Assistant", subtitle: "Choose knowledge-graph relationship search or document QA grounded in retrieved source text.", graphMode: "Graph search", documentMode: "Document QA", graphPlaceholder: "Example: What confirmed relationships exist between company A and company B?", documentPlaceholder: "Example: Summarize the main technical dependencies in this knowledge base.", documentScope: "Document scope", allDocuments: "All documents", scopeHelp: "Leave empty to search the entire knowledge base, or select one or more files for focused and cross-document QA.", run: "Run", answer: "Answer", trace: "Retrieval trace", suggested: "Try asking:", empty: "Enter a relationship or document question to begin.", required: "Enter a question before running the query." },
    resolution: { title: "Entity not in graph", help: "The system only answers from connected data. Scan uploaded documents or add a sourced relationship in the UI.", auto: "Search uploaded documents", manual: "Add sourced relationship", entity: "Target company", code: "Ticker (optional)", counterparty: "Related company/supplier", relation: "Relationship", direction: "Direction", incoming: "Related → target", outgoing: "Target → related", weight: "Percentage", source: "Source title", url: "Source URL", evidence: "Source excerpt", save: "Save and query again", uploadTip: "Automatic lookup scans files already parsed in Documents." },
    penetration: { title: "Knowledge Analysis", subtitle: "Discover traceable relationships across entities, documents, and evidence.", target: "Target entity", type: "Analysis mode", depth: "Depth", threshold: "Association strength", run: "Start analysis", entity: "Entity relationships", document: "Document associations", path: "Knowledge paths", citation: "Evidence chains", similarity: "Similar content", summary: "Summary", paths: "Knowledge paths" },
    documents: { title: "Document Center", subtitle: "Upload and parse knowledge documents into searchable passages and relationships.", upload: "Upload", extract: "Extract again", delete: "Delete", chunks: "View chunks", chunkTitle: "Parsed chunks", chunkEmpty: "No searchable chunks for this document.", name: "Name", format: "Format", parser: "Parser", size: "Size", empty: "No documents in this knowledge base.", knowledgeBase: "Knowledge base", hitTest: "Hit testing", hitTestHelp: "Enter a question to see which passages and ranking this knowledge base returns. Runs retrieval only — no answer model is used.", hitTestEmpty: "No passages matched. Try different wording or upload documents first." },
    datasources: { title: "Data Sources", subtitle: "Manage graph, vector, and external financial data connections.", connections: "Available data sources", connectionHelp: "Sources are grouped by type; forms open only when editing.", graphGroup: "Graph database", vectorGroup: "Vector database", apiGroup: "Third-party APIs", subscriptionGroup: "Subscriptions", neo4j: "Neo4j graph database", qdrant: "Qdrant vector database", companyApi: "Company data API", announcementApi: "Announcement REST API", financeRss: "Financial news RSS", uri: "Endpoint", user: "Username", password: "Password", apiKey: "API Key", syncSchedule: "Sync schedule", schedulePlaceholder: "Example: Daily 08:00 or 0 8 * * *", rssUrl: "RSS / Atom URL", configuredSecret: "Configuration complete", missingSecret: "Secret missing", addressConfigured: "URL configured", addressMissing: "URL missing", connected: "Connected", failed: "Connection failed", edit: "Edit", details: "Details", batchSave: "Save all", testAll: "Test all connections", testConnection: "Test connection", testing: "Testing connection…", secretSaved: "Secret saved securely; leave blank to keep it", close: "Close", noSchedule: "No schedule", save: "Save configuration", saved: "Data source configuration saved.", inventory: "Connected sources", type: "Type", endpoint: "Endpoint", schedule: "Schedule", status: "Status", enabled: "Enabled", disabled: "Disabled", addSource: "Add source", sourceName: "Name", delete: "Delete", deleted: "Data source deleted." },
    settings: { title: "Settings", subtitle: "Inspect graph, vector, and runtime architecture.", storage: "Storage connections", architecture: "Processing pipeline", configured: "Configured", fallback: "Development fallback", pipeline: ["Parse", "Extract", "Resolve", "Graph write", "Hybrid retrieve", "Risk analysis"] },
    evidence: { title: "Evidence", subtitle: "Every relationship links back to source text.", empty: "No evidence for this result." },
    details: { title: "Node details", empty: "Select a graph node to inspect it.", type: "Type", code: "Ticker", risk: "Risk", tags: "Tags" },
    metrics: { documents: "Knowledge documents", entities: "Knowledge entities", relations: "Knowledge relations", chunks: "Knowledge chunks" },
  },
} as const;

const locale = ref<Locale>((localStorage.getItem("knowledgerag-locale") as Locale) || "zh");
const t = computed(() => copy[locale.value]);
const naiveLocale = computed(() => locale.value === "zh" ? zhCN : undefined);
const naiveDateLocale = computed(() => locale.value === "zh" ? dateZhCN : undefined);
const themeOverrides: GlobalThemeOverrides = {
  common: {
    primaryColor: "#0e7c6b",
    primaryColorHover: "#128a77",
    primaryColorPressed: "#0a6153",
    primaryColorSuppl: "#e7f4f1",
    infoColor: "#2f5cc5",
    successColor: "#079455",
    warningColor: "#dc6803",
    errorColor: "#d92d20",
    borderRadius: "8px",
    borderRadiusSmall: "6px",
    fontFamily: 'Inter, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif',
    fontWeightStrong: "600",
  },
  Button: { borderRadiusMedium: "8px", borderRadiusSmall: "6px", fontWeight: "600" },
  Input: { borderRadius: "8px" },
  Card: { borderRadius: "12px" },
  Menu: {
    itemTextColor: "#4b5a6b",
    itemTextColorHover: "#0e7c6b",
    itemTextColorActive: "#0e7c6b",
    itemTextColorActiveHover: "#0e7c6b",
    itemTextColorChildActive: "#0e7c6b",
    itemTextColorChildActiveHover: "#0e7c6b",
    itemColorActive: "rgba(14, 124, 107, .09)",
    itemColorActiveHover: "rgba(14, 124, 107, .13)",
    itemColorActiveCollapsed: "rgba(14, 124, 107, .09)",
    itemColorHover: "rgba(16, 24, 40, .045)",
    itemIconColor: "#7a8aa0",
    itemIconColorHover: "#0e7c6b",
    itemIconColorActive: "#0e7c6b",
    itemIconColorActiveHover: "#0e7c6b",
    itemIconColorChildActive: "#0e7c6b",
    itemIconColorChildActiveHover: "#0e7c6b",
    itemBorderRadius: "8px",
    groupTextColor: "#98a2b3",
  },
};
// 当前页面的标题与副标题：吸顶页头随导航切换而更新。
const pageMeta = computed(() => ({
  workspace: { title: t.value.workspace.title, subtitle: t.value.workspace.subtitle },
  knowledge: { title: t.value.knowledge.title, subtitle: t.value.knowledge.subtitle },
  documents: { title: t.value.documents.title, subtitle: t.value.documents.subtitle },
  assistant: { title: t.value.search.title, subtitle: t.value.search.subtitle },
  analysis: { title: t.value.penetration.title, subtitle: t.value.penetration.subtitle },
  retrieval: { title: t.value.retrieval.title, subtitle: t.value.retrieval.subtitle },
  datasources: { title: t.value.datasources.title, subtitle: t.value.datasources.subtitle },
  settings: { title: t.value.settings.title, subtitle: t.value.settings.subtitle },
}[active.value]));
// 全局业务状态：hash 决定当前页面，后端数据只保留一份可信快照。
const legacySections: Record<string, Section> = { search: "assistant", penetration: "analysis" };
const initialSection = location.hash.replace("#", "");
const active = ref<Section>((legacySections[initialSection] ?? (initialSection as Section)) || "workspace");
const dashboard = ref<DashboardSummary | null>(null);
const fullGraph = ref<FinancialGraphData>({ nodes: [], edges: [] });
const knowledgeBaseGraph = ref<FinancialGraphData>({ nodes: [], edges: [] });
const documents = ref<DocumentInfo[]>([]);
const documentChunks = ref<DocumentChunkInfo[]>([]);
const documentChunksOpen = ref(false);
const documentChunksTitle = ref("");
const knowledgeBases = ref<KnowledgeBase[]>([]);
const selectedKnowledgeBaseId = ref(localStorage.getItem("knowledgerag-knowledge-base") || "default");
const selectedDocumentNames = ref<string[]>([]);
const knowledgeBaseModalOpen = ref(false);
const editingKnowledgeBaseId = ref<string | null>(null);
const knowledgeBaseForm = ref<KnowledgeBaseInput>({ name: "", description: "" });
const retrievalStats = ref<RetrievalAnalytics | null>(null);
const datasources = ref<DataSourceConfig[]>([]);
const customSources = ref<CustomDataSource[]>([]);
const datasourceConfig = ref<RuntimeDataSourceConfig | null>(null);
type DataSourceKey = "neo4j" | "qdrant" | "company" | "announcement" | "rss";
const datasourceDrawerOpen = ref(false);
const datasourceDrawerMode = ref<"edit" | "details">("edit");
const selectedDatasource = ref<DataSourceKey>("neo4j");
const lastConnectionTestAt = ref<string | null>(null);
const connectionTestResult = ref<{ success: boolean; message: string } | null>(null);
const customDrawerOpen = ref(false);
const customDrawerMode = ref<"create" | "edit" | "details">("create");
const editingCustomId = ref<string | null>(null);
const customTestResult = ref<{ success: boolean; message: string } | null>(null);
const customForm = ref<CustomDataSourceInput>({ name: "", type: "rest", endpoint: "", sync_schedule: "", enabled: true, api_key: null });
const datasourceForm = ref<RuntimeDataSourceConfigUpdate>({
  neo4j_uri: "bolt://localhost:7687",
  neo4j_user: "neo4j",
  neo4j_password: null,
  qdrant_url: "http://localhost:6333",
  qdrant_api_key: null,
  company_data_api_base: "",
  company_data_api_key: null,
  announcement_api_base: "",
  announcement_api_key: null,
  announcement_sync_schedule: "",
  finance_rss_url: "",
  finance_rss_sync_schedule: "",
});
const storage = ref<StorageStatus[]>([]);
const question = ref("");
const qaResult = ref<QAResponse | null>(null);
const documentRagResult = ref<DocumentRAGResponse | null>(null);
const queryMode = ref<"graph" | "document">("graph");
// 流式问答与回答反馈状态。
const streamingAnswer = ref("");
const isStreaming = ref(false);
const feedbackDone = ref(false);
const feedbackStats = ref<AnswerFeedbackStats | null>(null);
// 命中测试抽屉状态（只跑检索链路，不消耗回答模型）。
const retrievalTestOpen = ref(false);
const retrievalTestQuestion = ref("");
const retrievalTestBusy = ref(false);
const retrievalTestResult = ref<RetrievalPreview | null>(null);
const penetration = ref<PenetrationResponse | null>(null);
const selectedNode = ref<FinancialEntity | null>(null);
const showFullKnowledgeGraph = ref(false);
const targetEntityId = ref("company-huachen");
const analysisType = ref("entity_relationship");
const executedAnalysisType = ref<string | null>(null);
const depth = ref(3);
const threshold = ref(0);
const shockSimulation = ref(false);
const busy = ref<string | null>(null);
const error = ref<string | null>(null);
const notice = ref<string | null>(null);
const showManualRecord = ref(false);
const lookupMessage = ref<string | null>(null);
const manualRecord = ref<ManualFinancialRecord>({
  entity_name: "",
  entity_code: "",
  counterparty_name: "",
  relation_direction: "incoming",
  relation_type: "SUPPLIES_TO",
  relation_label: null,
  weight: null,
  source_title: "",
  source_url: "",
  evidence: "",
});

const selectedKnowledgeBase = computed(() => knowledgeBases.value.find((item) => item.id === selectedKnowledgeBaseId.value) ?? knowledgeBases.value[0] ?? null);
const selectedKnowledgeBaseDocuments = computed(() => documents.value.filter((item) => item.knowledge_base_id === selectedKnowledgeBaseId.value));
const knowledgeBaseOptions = computed(() => knowledgeBases.value.map((item) => ({ label: `${item.name} (${item.document_count})`, value: item.id })));
const documentScopeOptions = computed(() => selectedKnowledgeBaseDocuments.value.map((item) => ({
  label: item.source_name ?? item.name,
  value: item.source_name ?? item.name,
})));
const documentScopePlaceholder = computed(() => `${t.value.search.allDocuments} (${selectedKnowledgeBaseDocuments.value.length})`);
const retrievalBackendRows = computed(() => Object.entries(retrievalStats.value?.backend_counts ?? {}).sort((a, b) => b[1] - a[1]));
// 问答建议：取最近真实查询去重后作为推荐问题，对齐主流 RAG 产品的冷启动引导。
const questionSuggestions = computed(() => {
  const seen = new Set<string>();
  const suggestions: string[] = [];
  for (const item of retrievalStats.value?.recent_queries ?? []) {
    const question = item.question.trim();
    if (question && !seen.has(question)) {
      seen.add(question);
      suggestions.push(question);
    }
    if (suggestions.length >= 4) break;
  }
  return suggestions;
});

// 知识分析派生状态：目标可以是任意知识实体，文档节点由文档/证据模式按需展示。
const analyzableEntities = computed(() => knowledgeBaseGraph.value.nodes.filter((node) => node.type !== "Document"));
const targetOptions = computed(() => analyzableEntities.value.map((node) => ({ label: node.name, value: node.id })));
const relationTypesByAnalysis: Record<string, string[]> = {
  entity_relationship: ["HOLDS_SHARE", "OWNS", "SUPPLIES_TO", "CUSTOMER_OF", "GUARANTEE_FOR", "EMPLOYED_BY", "COMPETES_WITH"],
  document_association: ["MENTIONS"],
  knowledge_path: ["HOLDS_SHARE", "OWNS", "SUPPLIES_TO", "CUSTOMER_OF", "GUARANTEE_FOR", "EMPLOYED_BY", "COMPETES_WITH"],
  citation: ["MENTIONS"],
  similarity: [],
};
const selectedTarget = computed(() => analyzableEntities.value.find((node) => node.id === targetEntityId.value) ?? null);
const availableAnalysisTypes = computed(() => {
  if (!selectedTarget.value) return [];
  const incidentTypes = new Set(
    knowledgeBaseGraph.value.edges
      .filter((edge) => edge.source === selectedTarget.value?.id || edge.target === selectedTarget.value?.id)
      .map((edge) => edge.type),
  );
  return Object.entries(relationTypesByAnalysis)
    .filter(([, relationTypes]) => relationTypes.some((relationType) => incidentTypes.has(relationType)))
    .map(([analysis]) => analysis);
});
function analysisLabel(analysis: string) {
  /** 把内部分析类型转换成当前语言的界面名称。 */
  const labels: Record<string, string> = {
    entity_relationship: t.value.penetration.entity,
    document_association: t.value.penetration.document,
    knowledge_path: t.value.penetration.path,
    citation: t.value.penetration.citation,
    similarity: t.value.penetration.similarity,
  };
  return labels[analysis] ?? analysis;
}
const analysisOptions = computed(() => [
  "entity_relationship", "document_association", "knowledge_path", "citation", "similarity",
].map((analysis) => ({
  label: availableAnalysisTypes.value.includes(analysis)
    ? analysisLabel(analysis)
    : `${analysisLabel(analysis)} ${locale.value === "zh" ? "（暂无证据）" : "(No evidence)"}`,
  value: analysis,
})));
const analysisAvailability = computed(() => {
  if (!selectedTarget.value) {
    return locale.value === "zh"
      ? "选择目标实体后，将显示当前知识网络中可用的分析模式。"
      : "Select a target to see the analysis modes available in the current knowledge network.";
  }
  const availableLabels = availableAnalysisTypes.value.map(analysisLabel);
  const currentAvailable = availableAnalysisTypes.value.includes(analysisType.value);
  if (currentAvailable) {
    return locale.value === "zh"
      ? `“${selectedTarget.value.name}”可执行${analysisLabel(analysisType.value)}；可用模式：${availableLabels.join("、")}。`
      : `“${selectedTarget.value.name}” has verified relationships for ${analysisLabel(analysisType.value)}. Available: ${availableLabels.join(", ")}.`;
  }
  return locale.value === "zh"
    ? `“${selectedTarget.value.name}”暂无${analysisLabel(analysisType.value)}所需证据；可尝试：${availableLabels.join("、") || "上传包含实体关系或引用信息的文档"}。`
    : `“${selectedTarget.value.name}” has no evidence for ${analysisLabel(analysisType.value)}. Try: ${availableLabels.join(", ") || "uploading or recording a sourced relationship of this type"}.`;
});
const currentAnalysisAvailable = computed(() => availableAnalysisTypes.value.includes(analysisType.value));
const penetrationEmptyMessage = computed(() => {
  if (!penetration.value || !selectedTarget.value || currentAnalysisAvailable.value) return undefined;
  return locale.value === "zh"
    ? `“${selectedTarget.value.name}”暂无符合${analysisLabel(analysisType.value)}的可追溯知识关系。${availableAnalysisTypes.value.length ? `可切换到：${availableAnalysisTypes.value.map(analysisLabel).join("、")}。` : "请上传包含实体关系或引用信息的文档。"}`
    : `“${selectedTarget.value.name}” has no verified relationship for ${analysisLabel(analysisType.value)}.${availableAnalysisTypes.value.length ? ` Try: ${availableAnalysisTypes.value.map(analysisLabel).join(", ")}.` : " Upload or record a sourced relationship of this type."}`;
});
const manualRelationOptions = [
  { label: "供应", value: "SUPPLIES_TO" },
  { label: "持股", value: "HOLDS_SHARE" },
  { label: "担保", value: "GUARANTEE_FOR" },
  { label: "客户", value: "CUSTOMER_OF" },
  { label: "竞争", value: "COMPETES_WITH" },
];
const directionOptions = computed(() => [
  { label: t.value.resolution.incoming, value: "incoming" },
  { label: t.value.resolution.outgoing, value: "outgoing" },
]);
const datasourceGroups = computed(() => [
  { key: "graph", title: t.value.datasources.graphGroup, items: [datasourceCard("neo4j", t.value.datasources.neo4j, "Neo4j", "Bolt") ] },
  { key: "vector", title: t.value.datasources.vectorGroup, items: [datasourceCard("qdrant", t.value.datasources.qdrant, "Qdrant", "HTTP") ] },
  { key: "api", title: t.value.datasources.apiGroup, items: [
    datasourceCard("company", t.value.datasources.companyApi, "REST API", datasourceForm.value.company_data_api_base || "Base URL"),
    datasourceCard("announcement", t.value.datasources.announcementApi, "REST API", datasourceForm.value.announcement_sync_schedule || t.value.datasources.noSchedule),
  ] },
  { key: "subscription", title: t.value.datasources.subscriptionGroup, items: [datasourceCard("rss", t.value.datasources.financeRss, "RSS / Atom", datasourceForm.value.finance_rss_sync_schedule || t.value.datasources.noSchedule)] },
]);
// 自定义数据源按类型并入对应分组：REST 归"第三方 API"，RSS 归"资讯订阅"。
function customSourcesFor(groupKey: string) {
  const wanted = groupKey === "subscription" ? "rss" : "rest";
  return customSources.value.filter((item) => (groupKey === "subscription" || groupKey === "api") && item.type === wanted);
}
const customDrawerTitle = computed(() => {
  const name = customSources.value.find((item) => item.id === editingCustomId.value)?.name ?? "";
  if (customDrawerMode.value === "create") return t.value.datasources.addSource;
  if (customDrawerMode.value === "edit") return `${t.value.datasources.edit} · ${name}`;
  return `${t.value.datasources.details} · ${name}`;
});
const editingKeyConfigured = computed(() => customSources.value.find((item) => item.id === editingCustomId.value)?.api_key_configured ?? false);
const currentGraph = computed(() => {
  if (active.value === "analysis") {
    if (
      penetration.value?.root.id === targetEntityId.value
      && executedAnalysisType.value === analysisType.value
    ) return penetration.value.graph;
    return { nodes: selectedTarget.value ? [selectedTarget.value] : [], edges: [] };
  }
  if (queryMode.value === "document") return knowledgeBaseGraph.value;
  if (showFullKnowledgeGraph.value) return fullGraph.value;
  return qaResult.value?.graph.nodes.length ? qaResult.value.graph : fullGraph.value;
});
const currentEvidence = computed<EvidenceItem[]>(() => {
  if (active.value === "analysis") return penetration.value?.evidence ?? [];
  if (queryMode.value === "document") return documentRagResult.value?.sources ?? [];
  return qaResult.value?.evidence ?? [];
});
const evidenceTitle = computed(() => queryMode.value === "document"
  ? (locale.value === "zh" ? "引用来源" : "Sources")
  : t.value.evidence.title);
const evidenceSubtitle = computed(() => queryMode.value === "document"
  ? (locale.value === "zh" ? "仅展示本次回答实际引用的文档片段。" : "Only document excerpts used by this answer are shown.")
  : t.value.evidence.subtitle);

function evidencePreview(excerpt: string, limit = 280) {
  /** 默认展示紧凑证据摘要，完整原文仍可由用户按需展开核对。 */
  const normalized = excerpt.trim();
  return normalized.length > limit ? `${normalized.slice(0, limit)}…` : normalized;
}

type AnswerSegment = { kind: "text"; value: string } | { kind: "citation"; value: string; sourceIndex: number };
const documentAnswerSegments = computed<AnswerSegment[]>(() => {
  /** 把文档问答答案按行内引用标记 [N] 分段，供模板渲染成可点击的来源徽标。 */
  const answer = documentRagResult.value?.answer ?? "";
  return answer
    .split(/(\[\d{1,2}\])/g)
    .filter((part) => part.length > 0)
    .map((part): AnswerSegment => {
      const citation = part.match(/^\[(\d{1,2})\]$/);
      return citation
        ? { kind: "citation", value: part, sourceIndex: Number(citation[1]) - 1 }
        : { kind: "text", value: part };
    });
});
const documentAnswerHasCitations = computed(() => documentAnswerSegments.value.some((segment) => segment.kind === "citation"));
const highlightedSourceIndex = ref<number | null>(null);
let sourceHighlightTimer: number | undefined;
function jumpToSource(index: number) {
  /** 点击行内引用后滚动到右侧对应来源卡片并短暂高亮。 */
  const card = document.getElementById(`source-card-${index}`);
  if (!card) return;
  highlightedSourceIndex.value = index;
  window.clearTimeout(sourceHighlightTimer);
  sourceHighlightTimer = window.setTimeout(() => { highlightedSourceIndex.value = null; }, 2400);
  card.scrollIntoView({ behavior: "smooth", block: "center" });
}
const searchGraphEmptyMessage = computed(() => {
  /** 名称筛选没有关系边时给出准确说明，避免被理解成查询失败。 */
  const filterTrace = qaResult.value?.trace.find((entry) => entry.startsWith("名称筛选："));
  if (!filterTrace || !qaResult.value?.graph.nodes.length || qaResult.value.graph.edges.length) return undefined;
  return locale.value === "zh"
    ? `名称筛选已返回 ${qaResult.value.graph.nodes.length} 家企业；该查询只筛选公司名称，不生成关系连线。`
    : `The name filter returned ${qaResult.value.graph.nodes.length} companies. This list query does not generate relationship edges.`;
});

function selectSection(section: string) {
  /** 切换单页业务模块，并同步 URL hash 以支持刷新后恢复。 */
  active.value = section as Section;
  location.hash = section;
  error.value = null;
}

function selectKnowledgeBase(id: string) {
  selectedKnowledgeBaseId.value = id;
  localStorage.setItem("knowledgerag-knowledge-base", id);
  documentRagResult.value = null;
  penetration.value = null;
  executedAnalysisType.value = null;
  selectedDocumentNames.value = [];
  selectedNode.value = null;
  knowledgeBaseGraph.value = { nodes: [], edges: [] };
  void loadKnowledgeBaseGraph(id, []).catch((caught) => {
    if (selectedKnowledgeBaseId.value === id) {
      error.value = caught instanceof Error ? caught.message : String(caught);
    }
  });
}

function selectDocumentScope(names: string[]) {
  selectedDocumentNames.value = names;
  documentRagResult.value = null;
  penetration.value = null;
  executedAnalysisType.value = null;
  selectedNode.value = null;
  knowledgeBaseGraph.value = { nodes: [], edges: [] };
  void loadKnowledgeBaseGraph(selectedKnowledgeBaseId.value, names).catch((caught) => {
    error.value = caught instanceof Error ? caught.message : String(caught);
  });
}

async function loadKnowledgeBaseGraph(id: string, documentNames = selectedDocumentNames.value) {
  /** Only publish a fetched subgraph if the user has not switched knowledge bases meanwhile. */
  const requestedDocuments = [...documentNames];
  const graph = await api.graph(id, requestedDocuments);
  const scopeUnchanged = requestedDocuments.length === selectedDocumentNames.value.length
    && requestedDocuments.every((name) => selectedDocumentNames.value.includes(name));
  if (selectedKnowledgeBaseId.value === id && scopeUnchanged) {
    knowledgeBaseGraph.value = graph;
    if (!graph.nodes.some((node) => node.id === targetEntityId.value && node.type !== "Document")) {
      targetEntityId.value = graph.nodes.find((node) => node.type !== "Document")?.id ?? "";
    }
  }
}

function openKnowledgeBaseModal(item?: KnowledgeBase) {
  editingKnowledgeBaseId.value = item?.id ?? null;
  knowledgeBaseForm.value = { name: item?.name ?? "", description: item?.description ?? "" };
  knowledgeBaseModalOpen.value = true;
}

async function saveKnowledgeBase() {
  if (!knowledgeBaseForm.value.name.trim()) return;
  busy.value = "knowledge-base";
  error.value = null;
  try {
    const payload = { name: knowledgeBaseForm.value.name.trim(), description: knowledgeBaseForm.value.description.trim() };
    const saved = editingKnowledgeBaseId.value
      ? await api.updateKnowledgeBase(editingKnowledgeBaseId.value, payload)
      : await api.createKnowledgeBase(payload);
    knowledgeBaseModalOpen.value = false;
    selectKnowledgeBase(saved.id);
    await refresh();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function deleteKnowledgeBase(item: KnowledgeBase) {
  if (!confirm(`确认删除知识库“${item.name}”？`)) return;
  busy.value = "knowledge-base";
  try {
    await api.deleteKnowledgeBase(item.id);
    selectKnowledgeBase("default");
    await refresh();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

function openKnowledgeBaseDocuments(item: KnowledgeBase) {
  selectKnowledgeBase(item.id);
  selectSection("documents");
}

function switchLocale() {
  /** 切换中英文并记住用户选择。 */
  locale.value = locale.value === "zh" ? "en" : "zh";
  localStorage.setItem("knowledgerag-locale", locale.value);
}

function formatSize(size: number) {
  /** 把字节数格式化为文档列表中的可读大小。 */
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function metricLabel(key: string) {
  /** 翻译后端穿透指标键。 */
  const labels: Record<string, { zh: string; en: string }> = {
    affected_entities: { zh: "关联实体", en: "Related entities" },
    relation_count: { zh: "关系数量", en: "Relations" },
    high_risk_entities: { zh: "重点标记", en: "Highlighted nodes" },
    max_depth: { zh: "最大深度", en: "Max depth" },
    pagerank_leader: { zh: "关键枢纽", en: "Key hub" },
    traversal_backend: { zh: "遍历后端", en: "Traversal" },
  };
  return labels[key]?.[locale.value] ?? key;
}

function retrievalModeLabel(mode: string) {
  /** 检索日志保存稳定内部代码，界面显示清晰的产品名称。 */
  if (mode === "document") return t.value.retrieval.documentMode;
  if (mode === "graph") return t.value.retrieval.graphMode;
  return mode;
}

function retrievalBackendLabel(backend: string) {
  /** 将内部模式代码转换为用户可理解的检索链路名称。 */
  if (backend === "知识图谱") return t.value.retrieval.graphBackend;
  return backend;
}

function resolveQueryFocus(result: QAResponse): FinancialEntity | null {
  /** 从后端“实体链接”轨迹定位本次真正命中的图谱中心。 */
  const entityTrace = result.trace.find((entry) => entry.startsWith("实体链接："));
  const entityName = entityTrace?.replace("实体链接：", "").trim();
  return result.graph.nodes.find((node) => node.name === entityName) ?? result.graph.nodes[0] ?? null;
}

async function refresh() {
  /** 并行刷新所有页面共享数据；冷启动瞬时失败时最多重试两次。 */
  busy.value = "refresh";
  error.value = null;
  try {
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        const [summary, graph, docs, sources, status, sourceConfig, bases, analytics, customs, feedback] = await Promise.all([
          api.dashboard(), api.graph(), api.documents(), api.datasources(), api.storageStatus(), api.datasourceConfig(), api.knowledgeBases(), api.retrievalAnalytics(), api.customDatasources(), api.feedbackStats(),
        ]);
        dashboard.value = summary;
        fullGraph.value = graph;
        documents.value = docs;
        datasources.value = sources;
        storage.value = status;
        datasourceConfig.value = sourceConfig;
        knowledgeBases.value = bases;
        retrievalStats.value = analytics;
        customSources.value = customs;
        feedbackStats.value = feedback;
        if (!bases.some((item) => item.id === selectedKnowledgeBaseId.value)) selectKnowledgeBase(bases[0]?.id ?? "default");
        selectedDocumentNames.value = selectedDocumentNames.value.filter((name) =>
          docs.some((document) => document.knowledge_base_id === selectedKnowledgeBaseId.value && (document.source_name ?? document.name) === name),
        );
        await loadKnowledgeBaseGraph(selectedKnowledgeBaseId.value, selectedDocumentNames.value);
        datasourceForm.value = {
          neo4j_uri: sourceConfig.neo4j_uri,
          neo4j_user: sourceConfig.neo4j_user,
          neo4j_password: null,
          qdrant_url: sourceConfig.qdrant_url,
          qdrant_api_key: null,
          company_data_api_base: sourceConfig.company_data_api_base,
          company_data_api_key: null,
          announcement_api_base: sourceConfig.announcement_api_base,
          announcement_api_key: null,
          announcement_sync_schedule: sourceConfig.announcement_sync_schedule,
          finance_rss_url: sourceConfig.finance_rss_url,
          finance_rss_sync_schedule: sourceConfig.finance_rss_sync_schedule,
        };
        if (!analyzableEntities.value.some((node) => node.id === targetEntityId.value)) {
          targetEntityId.value = analyzableEntities.value[0]?.id ?? "";
        }
        return;
      } catch (caught) {
        if (attempt === 2) throw caught;
        await new Promise((resolve) => window.setTimeout(resolve, 800 * (attempt + 1)));
      }
    }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function saveDatasourceConfig() {
  /** 保存数据源表单，随后刷新连接状态并清空内存中的密钥明文。 */
  busy.value = "datasource-config";
  error.value = null;
  try {
    datasourceConfig.value = await api.updateDatasourceConfig(datasourceForm.value);
    datasourceForm.value.neo4j_password = null;
    datasourceForm.value.qdrant_api_key = null;
    datasourceForm.value.company_data_api_key = null;
    datasourceForm.value.announcement_api_key = null;
    const [sources, status] = await Promise.all([api.datasources(), api.storageStatus()]);
    datasources.value = sources;
    storage.value = status;
    notice.value = t.value.datasources.saved;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

function datasourceCard(key: DataSourceKey, name: string, kind: string, meta: string): { key: DataSourceKey; name: string; kind: string; meta: string; status: "warning" | "success" | "error"; label: string; detail: string } {
  /** 合并配置完整性和实时健康状态，生成一个数据源卡片模型。 */
  const storageItem = key === "neo4j" ? storage.value.find((item) => item.service === "Neo4j") : key === "qdrant" ? storage.value.find((item) => item.service === "Qdrant") : undefined;
  const configured = key === "neo4j" ? Boolean(datasourceConfig.value?.neo4j_password_configured)
    : key === "qdrant" ? Boolean(datasourceForm.value.qdrant_url)
      : key === "company" ? Boolean(datasourceForm.value.company_data_api_base && datasourceConfig.value?.company_data_api_key_configured)
        : key === "announcement" ? Boolean(datasourceForm.value.announcement_api_base && datasourceConfig.value?.announcement_api_key_configured)
          : Boolean(datasourceForm.value.finance_rss_url);
  if (!configured) return { key, name, kind, meta, status: "warning", label: key === "rss" ? t.value.datasources.addressMissing : t.value.datasources.missingSecret, detail: t.value.datasources.connectionHelp };
  if (storageItem) return { key, name, kind, meta, status: storageItem.available ? "success" : "error", label: storageItem.available ? t.value.datasources.connected : t.value.datasources.failed, detail: storageItem.detail };
  return { key, name, kind, meta, status: "success", label: t.value.datasources.configuredSecret, detail: lastConnectionTestAt.value ? `${t.value.datasources.testConnection}: ${lastConnectionTestAt.value}` : t.value.datasources.connectionHelp };
}

function openDatasource(key: DataSourceKey, mode: "edit" | "details") {
  /** 打开指定数据源的编辑或只读详情抽屉。 */
  selectedDatasource.value = key;
  datasourceDrawerMode.value = mode;
  datasourceDrawerOpen.value = true;
  connectionTestResult.value = null;
}

function openCustomDrawer(source: CustomDataSource | null, mode: "create" | "edit" | "details", type: "rest" | "rss" = "rest") {
  /** 打开自定义数据源的新增/编辑/详情抽屉。 */
  editingCustomId.value = source?.id ?? null;
  customDrawerMode.value = mode;
  customForm.value = source
    ? { name: source.name, type: source.type, endpoint: source.endpoint, sync_schedule: source.sync_schedule ?? "", enabled: source.enabled, api_key: null }
    : { name: "", type, endpoint: "", sync_schedule: "", enabled: true, api_key: null };
  customTestResult.value = null;
  customDrawerOpen.value = true;
}

async function saveCustomSource() {
  /** 保存自定义数据源；名称和接入地址为必填。 */
  if (!customForm.value.name.trim() || !customForm.value.endpoint.trim()) {
    error.value = locale.value === "zh" ? "请填写数据源名称和接入地址。" : "Please fill in the name and endpoint.";
    return;
  }
  busy.value = "custom-source";
  error.value = null;
  try {
    const payload: CustomDataSourceInput = { ...customForm.value, name: customForm.value.name.trim(), endpoint: customForm.value.endpoint.trim() };
    if (editingCustomId.value) await api.updateCustomDatasource(editingCustomId.value, payload);
    else await api.createCustomDatasource(payload);
    customSources.value = await api.customDatasources();
    customDrawerOpen.value = false;
    notice.value = t.value.datasources.saved;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function removeCustomSource(source: CustomDataSource) {
  /** 确认后删除自定义数据源，并同步本地列表。 */
  if (!confirm(locale.value === "zh" ? `确认删除数据源「${source.name}」？` : `Delete data source "${source.name}"?`)) return;
  busy.value = `custom-${source.id}`;
  try {
    await api.deleteCustomDatasource(source.id);
    customSources.value = customSources.value.filter((item) => item.id !== source.id);
    notice.value = t.value.datasources.deleted;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function testCustomSource() {
  /** 对已保存的自定义数据源发起即时连通性测试。 */
  if (!editingCustomId.value) return;
  busy.value = "custom-test";
  customTestResult.value = null;
  try {
    const result = await api.testCustomDatasource(editingCustomId.value);
    customTestResult.value = { success: result.success, message: result.message };
  } catch (caught) {
    customTestResult.value = { success: false, message: caught instanceof Error ? caught.message : String(caught) };
  } finally {
    busy.value = null;
  }
}

async function testAllConnections() {
  /** 重新获取所有存储服务的实时可用状态。 */
  busy.value = "datasource-test";
  error.value = null;
  try {
    storage.value = await api.storageStatus();
    lastConnectionTestAt.value = new Date().toLocaleString(locale.value === "zh" ? "zh-CN" : "en-US");
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function saveDatasourceDrawer() {
  /** 保存当前抽屉配置，成功后关闭抽屉。 */
  await saveDatasourceConfig();
  if (!error.value) datasourceDrawerOpen.value = false;
}

function savedSecretPlaceholder(key: DataSourceKey) {
  /** 密钥不回显，用占位文字说明服务器是否已保存原值。 */
  const configured = key === "neo4j" ? datasourceConfig.value?.neo4j_password_configured
    : key === "qdrant" ? datasourceConfig.value?.qdrant_api_key_configured
      : key === "company" ? datasourceConfig.value?.company_data_api_key_configured
        : key === "announcement" ? datasourceConfig.value?.announcement_api_key_configured : false;
  return configured ? t.value.datasources.secretSaved : t.value.datasources.missingSecret;
}

async function testSelectedDatasource() {
  /** 使用抽屉中的未保存参数即时测试连接，并实时更新对应卡片状态。 */
  busy.value = "datasource-test-one";
  connectionTestResult.value = null;
  const payload = selectedDatasource.value === "neo4j" ? { source_id: "neo4j", endpoint: datasourceForm.value.neo4j_uri, username: datasourceForm.value.neo4j_user, secret: datasourceForm.value.neo4j_password }
    : selectedDatasource.value === "qdrant" ? { source_id: "qdrant", endpoint: datasourceForm.value.qdrant_url, secret: datasourceForm.value.qdrant_api_key }
      : selectedDatasource.value === "company" ? { source_id: "company", endpoint: datasourceForm.value.company_data_api_base, secret: datasourceForm.value.company_data_api_key }
        : selectedDatasource.value === "announcement" ? { source_id: "announcement", endpoint: datasourceForm.value.announcement_api_base, secret: datasourceForm.value.announcement_api_key }
          : { source_id: "rss", endpoint: datasourceForm.value.finance_rss_url };
  if (!payload.endpoint.trim()) {
    connectionTestResult.value = { success: false, message: `${t.value.datasources.uri}${t.value.datasources.addressMissing}` };
    busy.value = null;
    return;
  }
  try {
    const result = await api.testDatasource(payload);
    connectionTestResult.value = result;
    if (result.success) {
      if (selectedDatasource.value === "neo4j" || selectedDatasource.value === "qdrant") {
        const serviceName = selectedDatasource.value === "neo4j" ? "Neo4j" : "Qdrant";
        const current = storage.value.find((item) => item.service === serviceName);
        const succeeded: StorageStatus = {
          service: serviceName,
          configured: true,
          available: true,
          endpoint: payload.endpoint,
          detail: result.message,
        };
        storage.value = current
          ? storage.value.map((item) => item.service === serviceName ? succeeded : item)
          : [...storage.value, succeeded];
      }
      lastConnectionTestAt.value = new Date(result.tested_at).toLocaleString(locale.value === "zh" ? "zh-CN" : "en-US");
    }
  } catch (caught) {
    connectionTestResult.value = { success: false, message: caught instanceof Error ? caught.message : String(caught) };
  } finally {
    busy.value = null;
  }
}

async function runQuery() {
  /** 按当前模式执行图谱查询或流式文档 RAG，并同步对应的证据展示。 */
  if (!question.value.trim()) {
    error.value = t.value.search.required;
    return;
  }
  busy.value = "query";
  error.value = null;
  feedbackDone.value = false;
  try {
    if (queryMode.value === "document") {
      await askDocumentStream();
      return;
    }
    qaResult.value = await api.qa(question.value);
    documentRagResult.value = null;
    showFullKnowledgeGraph.value = false;
    selectedNode.value = resolveQueryFocus(qaResult.value);
    if (qaResult.value.unresolved_entity) {
      manualRecord.value.entity_name = qaResult.value.unresolved_entity;
      lookupMessage.value = null;
    }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function askDocumentStream() {
  /** 流式文档问答：SSE 逐 token 渲染，最终事件携带完整权威结果（含引用与轨迹）。 */
  isStreaming.value = true;
  streamingAnswer.value = "";
  documentRagResult.value = null;
  qaResult.value = null;
  try {
    const response = await fetch("/api/v1/rag/qa/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: question.value, knowledge_base_id: selectedKnowledgeBaseId.value, document_names: selectedDocumentNames.value }),
    });
    if (!response.ok || !response.body) throw new Error(`请求失败：HTTP ${response.status}`);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed.startsWith("data:")) continue;
        const event = JSON.parse(trimmed.slice(5).trim());
        if (event.type === "token") streamingAnswer.value += event.value;
        else if (event.type === "final") {
          documentRagResult.value = event.result;
          streamingAnswer.value = "";
        }
      }
    }
    await loadKnowledgeBaseGraph(selectedKnowledgeBaseId.value, selectedDocumentNames.value);
    showFullKnowledgeGraph.value = true;
    selectedNode.value = null;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    isStreaming.value = false;
    streamingAnswer.value = "";
  }
}

async function sendFeedback(rating: "up" | "down") {
  /** 记录一次回答反馈；失败时静默，不打断问答流程。 */
  if (!qaResult.value && !documentRagResult.value) return;
  try {
    feedbackStats.value = await api.recordFeedback(rating, question.value, queryMode.value);
    feedbackDone.value = true;
  } catch {
    feedbackDone.value = true;
  }
}

async function runRetrievalTest() {
  /** 命中测试：查看当前范围会命中哪些原文片段及排序，不消耗回答模型。 */
  if (!retrievalTestQuestion.value.trim()) return;
  retrievalTestBusy.value = true;
  try {
    retrievalTestResult.value = await api.retrievalTest(retrievalTestQuestion.value, selectedKnowledgeBaseId.value, selectedDocumentNames.value);
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    retrievalTestBusy.value = false;
  }
}

function restoreFullKnowledgeGraph() {
  /** 恢复知识库完整关系图，同时保留当前问答结论和证据链。 */
  showFullKnowledgeGraph.value = true;
  selectedNode.value = null;
}

async function lookupUnresolvedEntity() {
  /** 在上传文档中自动查找未命中实体，成功入图后重新查询。 */
  const name = manualRecord.value.entity_name.trim();
  if (!name) return;
  busy.value = "lookup";
  try {
    const result = await api.lookupEntity(name);
    lookupMessage.value = result.message;
    if (result.entity) {
      await refresh();
      question.value = `${name}有哪些已确认的关联关系？`;
      await runQuery();
    } else {
      notice.value = result.message;
    }
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function saveManualRecord() {
  /** 保存用户补充的带来源关系，并刷新图谱和问答结果。 */
  busy.value = "manual";
  error.value = null;
  try {
    qaResult.value = await api.addManualRecord({
      ...manualRecord.value,
      counterparty_name: manualRecord.value.counterparty_name?.trim() || null,
      entity_code: manualRecord.value.entity_code?.trim() || null,
      source_url: manualRecord.value.source_url?.trim() || null,
      weight: manualRecord.value.weight === null || manualRecord.value.weight === undefined ? null : Number(manualRecord.value.weight),
    });
    question.value = `${manualRecord.value.entity_name}有哪些已确认的关联关系？`;
    selectedNode.value = qaResult.value.graph.nodes.find((node) => node.name === manualRecord.value.entity_name) ?? qaResult.value.graph.nodes[0] ?? null;
    showManualRecord.value = false;
    notice.value = "关系已录入并更新到知识图谱，重新提问即可在回答中看到这条关系。";
    await refresh();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function runPenetration() {
  /** 按当前目标、策略、深度和阈值执行多跳关系分析。 */
  if (!targetEntityId.value) return;
  busy.value = "penetration";
  error.value = null;
  try {
    penetration.value = await api.penetrate({
      entity_id: targetEntityId.value,
      analysis_type: analysisType.value,
      depth: depth.value,
      threshold: threshold.value,
      shock_simulation: shockSimulation.value,
      knowledge_base_id: selectedKnowledgeBaseId.value,
      document_names: selectedDocumentNames.value,
    });
    executedAnalysisType.value = analysisType.value;
    selectedNode.value = penetration.value.root;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function uploadFile(file: File) {
  /** 上传并入图一个投研文件，再刷新全部共享数据。 */
  busy.value = "upload";
  try {
    const result = await api.upload(file, selectedKnowledgeBaseId.value);
    // 面向用户的入库结果：只讲清"入了什么、接下来能做什么"，LangGraph 节点等实现细节留在后端日志。
    const storageNote = result.rag_backend === "local" ? "已使用本地检索索引" : "已同步至向量数据库";
    notice.value = `「${result.document_name}」已成功入库：识别出 ${result.entities_created} 个实体、${result.relations_created} 条关系，文档已切分为 ${result.rag_chunks_indexed} 个可检索片段（${storageNote}）。现在可以在「智能问答」中就这份文档提问。`;
    await refresh();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
    throw caught;
  } finally {
    busy.value = null;
  }
}

function uploadFromNaive(options: UploadCustomRequestOptions) {
  /** 把 Naive UI 上传协议适配到 uploadFile Promise。 */
  const rawFile = options.file.file;
  if (!rawFile) {
    options.onError();
    return;
  }
  uploadFile(rawFile).then(options.onFinish).catch(options.onError);
}

async function extractDocument(name: string) {
  /** 重新抽取同名文档，并用新实体关系替换旧结果。 */
  busy.value = name;
  try {
    const result = await api.extract(name);
    notice.value = `「${result.document_name}」已按最新规则重新解析：识别出 ${result.entities_created} 个实体、${result.relations_created} 条关系，并更新了 ${result.rag_chunks_indexed} 个可检索片段。`;
    await refresh();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function openDocumentChunks(doc: DocumentInfo) {
  /** 加载并展示当前真正参与检索的分块，便于检查解析质量。 */
  busy.value = `chunks:${doc.name}`;
  try {
    documentChunks.value = await api.documentChunks(doc.name);
    documentChunksTitle.value = `${t.value.documents.chunkTitle} · ${doc.source_name ?? doc.name}`;
    documentChunksOpen.value = true;
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

async function deleteDocument(name: string) {
  /** 确认后删除文件以及该文件贡献的证据关系；先本地移除行，避免刷新期间可再次点击。 */
  if (!confirm(`确认删除 ${name}？对应文档证据关系也会移除。`)) return;
  busy.value = name;
  try {
    await api.deleteDocument(name);
    documents.value = documents.value.filter((item) => item.name !== name);
    await refresh();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    busy.value = null;
  }
}

onMounted(() => {
  window.addEventListener("hashchange", () => {
    const hash = location.hash.replace("#", "");
    const section = legacySections[hash] ?? hash as Section;
    if (["workspace", "knowledge", "documents", "assistant", "analysis", "retrieval", "datasources", "settings"].includes(section)) active.value = section;
  });
  refresh();
});
</script>

<template>
  <n-config-provider :theme-overrides="themeOverrides" :locale="naiveLocale" :date-locale="naiveDateLocale">
  <n-message-provider>
  <div class="app-shell">
    <Sidebar :active="active" :labels="t.nav" @select="selectSection" />

    <main class="workspace">
      <header class="topbar">
        <div class="topbar-heading">
          <h1>{{ pageMeta.title }}</h1>
          <p>{{ pageMeta.subtitle }}</p>
        </div>
        <div class="topbar-actions">
          <n-button circle secondary title="Language" @click="switchLocale"><Languages :size="17" /></n-button>
          <n-button circle secondary :title="t.refresh" :loading="busy === 'refresh'" @click="refresh"><RefreshCw v-if="busy !== 'refresh'" :size="17" /></n-button>
        </div>
      </header>

      <n-alert v-if="error" class="app-alert" type="error" :title="error" closable @close="error = null" />
      <n-alert v-if="notice" class="app-alert" type="success" :title="notice" closable @close="notice = null" />

      <section class="metric-strip">
        <article class="metric-card"><span class="metric-icon tone-teal"><FileSearch :size="19" /></span><div class="metric-body"><span class="metric-label">{{ t.metrics.documents }}</span><strong class="metric-value">{{ dashboard?.documents ?? 0 }}</strong></div></article>
        <article class="metric-card"><span class="metric-icon tone-blue"><Building2 :size="19" /></span><div class="metric-body"><span class="metric-label">{{ t.metrics.entities }}</span><strong class="metric-value">{{ dashboard?.entities ?? 0 }}</strong></div></article>
        <article class="metric-card"><span class="metric-icon tone-violet"><Network :size="19" /></span><div class="metric-body"><span class="metric-label">{{ t.metrics.relations }}</span><strong class="metric-value">{{ dashboard?.relations ?? 0 }}</strong></div></article>
        <article class="metric-card"><span class="metric-icon tone-amber"><Layers3 :size="19" /></span><div class="metric-body"><span class="metric-label">{{ t.metrics.chunks }}</span><strong class="metric-value">{{ dashboard?.knowledge_chunks ?? 0 }}</strong></div></article>
      </section>

      <section v-if="active === 'workspace'" class="single-page workspace-page">
        <div class="section-heading"><div><h2>{{ t.workspace.title }}</h2><p>{{ t.workspace.subtitle }}</p></div></div>
        <div class="workspace-grid">
          <section class="workspace-panel">
            <div class="panel-title"><h3>{{ t.workspace.knowledge }}</h3><n-button text type="primary" @click="selectSection('knowledge')">{{ locale === 'zh' ? '管理' : 'Manage' }}</n-button></div>
            <div v-if="knowledgeBases.length" class="compact-list"><button v-for="item in knowledgeBases.slice(0, 5)" :key="item.id" type="button" @click="openKnowledgeBaseDocuments(item)"><span><strong>{{ item.name }}</strong><small>{{ item.description || '-' }}</small></span><n-tag size="small" :bordered="false">{{ item.document_count }} {{ t.knowledge.documents }}</n-tag></button></div>
            <p v-else class="empty-copy">{{ t.workspace.noKnowledge }}</p>
          </section>
          <section class="workspace-panel recent-panel">
            <div class="panel-title"><h3>{{ t.workspace.recent }}</h3><n-button text type="primary" @click="selectSection('retrieval')">{{ locale === 'zh' ? '查看分析' : 'View analytics' }}</n-button></div>
            <div v-if="retrievalStats?.recent_queries.length" class="compact-list query-list"><button v-for="item in retrievalStats.recent_queries.slice(0, 6)" :key="item.id" type="button" @click="question = item.question; selectSection('assistant')"><span><strong>{{ item.question }}</strong><small>{{ item.backend }} · {{ item.duration_ms }} ms</small></span><n-tag size="small" :type="item.source_count ? 'success' : 'default'" :bordered="false">{{ item.source_count }} {{ t.retrieval.sources }}</n-tag></button></div>
            <p v-else class="empty-copy">{{ t.workspace.noQueries }}</p>
          </section>
        </div>
      </section>

      <section v-else-if="active === 'knowledge'" class="single-page knowledge-page">
        <div class="section-heading"><div><h2>{{ t.knowledge.title }}</h2><p>{{ t.knowledge.subtitle }}</p></div><n-button type="primary" @click="openKnowledgeBaseModal()"><template #icon><Plus :size="17" /></template>{{ t.knowledge.create }}</n-button></div>
        <div v-if="knowledgeBases.length" class="knowledge-grid">
          <article v-for="item in knowledgeBases" :key="item.id" class="knowledge-card" :class="{ selected: item.id === selectedKnowledgeBaseId }">
            <div class="knowledge-card-head"><span><FolderKanban :size="21" /></span><n-tag size="small" :type="item.id === selectedKnowledgeBaseId ? 'success' : 'default'" :bordered="false">{{ item.document_count }} {{ t.knowledge.documents }}</n-tag></div>
            <h3>{{ item.name }}</h3><p>{{ item.description || '-' }}</p><small>{{ t.knowledge.updated }}：{{ new Date(item.updated_at).toLocaleString() }}</small>
            <div class="knowledge-actions"><n-button text type="primary" @click="openKnowledgeBaseDocuments(item)">{{ t.knowledge.enter }}</n-button><n-button text @click="openKnowledgeBaseModal(item)">{{ t.knowledge.edit }}</n-button><n-button v-if="item.id !== 'default'" text type="error" :disabled="item.document_count > 0" @click="deleteKnowledgeBase(item)">{{ t.knowledge.delete }}</n-button></div>
          </article>
        </div>
        <div v-else class="empty-state">
          <span class="empty-icon"><FolderKanban :size="26" /></span>
          <h3>{{ t.knowledge.empty }}</h3>
          <p>{{ t.knowledge.emptyHint }}</p>
          <n-button type="primary" @click="openKnowledgeBaseModal()"><template #icon><Plus :size="16" /></template>{{ t.knowledge.create }}</n-button>
        </div>
      </section>

      <section v-else-if="active === 'assistant'" class="page-layout search-layout">
        <div class="primary-column">
          <div class="section-heading"><div><h2>{{ t.search.title }}</h2><p>{{ t.search.subtitle }}</p></div></div>
          <div class="query-composer">
            <n-radio-group v-model:value="queryMode" class="query-mode-switch" size="medium">
              <n-radio-button value="graph">{{ t.search.graphMode }}</n-radio-button>
              <n-radio-button value="document">{{ t.search.documentMode }}</n-radio-button>
            </n-radio-group>
            <n-select v-if="queryMode === 'document'" class="query-knowledge-select" :value="selectedKnowledgeBaseId" :options="knowledgeBaseOptions" :placeholder="t.documents.knowledgeBase" @update:value="selectKnowledgeBase(String($event))" />
            <div v-if="queryMode === 'document'" class="document-scope-field"><span>{{ t.search.documentScope }}</span><n-select multiple clearable :value="selectedDocumentNames" :options="documentScopeOptions" :placeholder="documentScopePlaceholder" max-tag-count="responsive" @update:value="selectDocumentScope" /><small>{{ t.search.scopeHelp }}</small></div>
            <n-input v-model:value="question" class="query-input" type="textarea" :autosize="{ minRows: 3, maxRows: 7 }" :placeholder="queryMode === 'graph' ? t.search.graphPlaceholder : t.search.documentPlaceholder" @keydown.ctrl.enter="runQuery" />
            <n-button type="primary" size="large" :loading="busy === 'query'" @click="runQuery"><template #icon><Search :size="17" /></template>{{ t.search.run }}</n-button>
            <div v-if="!qaResult && !documentRagResult && questionSuggestions.length" class="question-suggestions">
              <span>{{ t.search.suggested }}</span>
              <div class="suggestion-chips">
                <button v-for="suggestion in questionSuggestions" :key="suggestion" type="button" :title="suggestion" @click="question = suggestion; runQuery()">{{ suggestion }}</button>
              </div>
            </div>
          </div>
          <div class="answer-region">
            <h3>{{ t.search.answer }}</h3>
            <p v-if="isStreaming" class="answer-streaming">{{ streamingAnswer }}<span class="stream-cursor"></span></p>
            <p v-else-if="queryMode === 'graph'">{{ qaResult?.answer ?? t.search.empty }}</p>
            <p v-else-if="documentAnswerHasCitations" class="answer-cited"><template v-for="(segment, segmentIndex) in documentAnswerSegments" :key="segmentIndex"><template v-if="segment.kind === 'text'">{{ segment.value }}</template><button v-else class="citation-badge" type="button" :title="locale === 'zh' ? `跳转到来源 ${segment.sourceIndex + 1}` : `Jump to source ${segment.sourceIndex + 1}`" @click="jumpToSource(segment.sourceIndex)">{{ segment.sourceIndex + 1 }}</button></template></p>
            <p v-else>{{ documentRagResult?.answer ?? t.search.empty }}</p>
            <div v-if="!isStreaming && (qaResult || documentRagResult)" class="feedback-row">
              <template v-if="!feedbackDone">
                <span>{{ locale === 'zh' ? '这个回答有帮助吗？' : 'Was this helpful?' }}</span>
                <n-button text size="tiny" :title="locale === 'zh' ? '有帮助' : 'Helpful'" @click="sendFeedback('up')"><ThumbsUp :size="15" /></n-button>
                <n-button text size="tiny" :title="locale === 'zh' ? '没帮助' : 'Not helpful'" @click="sendFeedback('down')"><ThumbsDown :size="15" /></n-button>
              </template>
              <span v-else class="feedback-done">{{ locale === 'zh' ? '已收到反馈，谢谢！' : 'Thanks for your feedback!' }}</span>
            </div>
            <div v-if="(queryMode === 'graph' ? qaResult?.trace : documentRagResult?.trace)?.length" class="trace-list"><n-tag v-for="step in (queryMode === 'graph' ? qaResult?.trace : documentRagResult?.trace)" :key="step" size="small" :bordered="false">{{ step }}</n-tag></div>
          </div>
          <div v-if="queryMode === 'graph' && qaResult?.unresolved_entity" class="resolution-panel">
            <div class="resolution-heading">
              <div><h3>{{ t.resolution.title }}：{{ qaResult.unresolved_entity }}</h3><p>{{ t.resolution.help }}</p></div>
              <n-button secondary :loading="busy === 'lookup'" @click="lookupUnresolvedEntity"><template #icon><FileSearch :size="16" /></template>{{ t.resolution.auto }}</n-button>
              <n-button type="primary" @click="showManualRecord = !showManualRecord"><template #icon><Plus :size="16" /></template>{{ t.resolution.manual }}</n-button>
            </div>
            <p class="lookup-note">{{ lookupMessage ?? t.resolution.uploadTip }}</p>
            <n-form v-if="showManualRecord" class="manual-record-form" label-placement="top" size="small" @submit.prevent="saveManualRecord">
              <n-form-item :label="t.resolution.entity" required><n-input v-model:value="manualRecord.entity_name" /></n-form-item>
              <n-form-item :label="t.resolution.code"><n-input v-model:value="manualRecord.entity_code" /></n-form-item>
              <n-form-item :label="t.resolution.counterparty"><n-input v-model:value="manualRecord.counterparty_name" /></n-form-item>
              <n-form-item :label="t.resolution.relation"><n-select v-model:value="manualRecord.relation_type" :options="manualRelationOptions" /></n-form-item>
              <n-form-item :label="t.resolution.direction"><n-select v-model:value="manualRecord.relation_direction" :options="directionOptions" /></n-form-item>
              <n-form-item :label="t.resolution.weight"><n-input-number v-model:value="manualRecord.weight" :min="0" :max="100" :precision="2" /></n-form-item>
              <n-form-item :label="t.resolution.source" required><n-input v-model:value="manualRecord.source_title" /></n-form-item>
              <n-form-item :label="t.resolution.url"><n-input v-model:value="manualRecord.source_url" /></n-form-item>
              <n-form-item class="evidence-input" :label="t.resolution.evidence" required><n-input v-model:value="manualRecord.evidence" type="textarea" :autosize="{ minRows: 3, maxRows: 6 }" /></n-form-item>
              <n-button type="primary" attr-type="submit" :loading="busy === 'manual'"><template #icon><CheckCircle2 :size="16" /></template>{{ t.resolution.save }}</n-button>
            </n-form>
          </div>
          <FinancialGraph :graph="currentGraph" :include-documents="queryMode === 'document'" :selected-id="selectedNode?.id" :empty-message="searchGraphEmptyMessage" reset-label="恢复全部关系" @select="selectedNode = $event" @reset="restoreFullKnowledgeGraph" />
        </div>
        <aside class="inspector-column">
          <div class="inspector-section">
            <h3>{{ t.details.title }}</h3>
            <div v-if="selectedNode" class="entity-details">
              <div class="entity-avatar" :class="selectedNode.risk_level">{{ selectedNode.name.slice(0, 1) }}</div>
              <strong>{{ selectedNode.name }}</strong><span>{{ selectedNode.code }}</span>
              <dl><dt>{{ t.details.type }}</dt><dd>{{ selectedNode.type }}</dd><dt>{{ t.details.risk }}</dt><dd>{{ selectedNode.risk_level }}</dd><dt>{{ t.details.tags }}</dt><dd>{{ selectedNode.tags.join("、") || "-" }}</dd></dl>
            </div>
            <p v-else class="empty-copy">{{ t.details.empty }}</p>
            <div v-if="currentGraph.nodes.length" class="node-quick-list">
              <button v-for="node in currentGraph.nodes" :key="node.id" type="button" :class="{ active: selectedNode?.id === node.id }" @click="selectedNode = node">
                <span :class="`risk-${node.risk_level}`"></span>{{ node.name }}
              </button>
            </div>
          </div>
          <div class="inspector-section evidence-section"><h3>{{ evidenceTitle }}</h3><p class="section-help">{{ evidenceSubtitle }}</p>
            <article v-for="(item, index) in currentEvidence" :key="`${item.document_id}-${item.relation_id}`" :id="queryMode === 'document' ? `source-card-${index}` : undefined" :class="{ 'source-highlight': queryMode === 'document' && highlightedSourceIndex === index }"><strong>{{ locale === "zh" ? `来源 ${item.index ?? index + 1} · ${item.title}` : `Source ${item.index ?? index + 1} · ${item.title}` }}</strong><p>{{ evidencePreview(item.excerpt) }}</p><details v-if="item.excerpt.length > 280"><summary>{{ locale === "zh" ? "查看完整原文片段" : "View full excerpt" }}</summary><p>{{ item.excerpt }}</p></details><span v-if="item.path">{{ item.path }}</span></article>
            <p v-if="!currentEvidence.length" class="empty-copy">{{ t.evidence.empty }}</p>
          </div>
        </aside>
      </section>

      <section v-else-if="active === 'analysis'" class="penetration-page">
        <div class="section-heading"><div><h2>{{ t.penetration.title }}</h2><p>{{ t.penetration.subtitle }}</p></div></div>
        <div class="analysis-scope-toolbar">
          <label><span>{{ t.documents.knowledgeBase }}</span><n-select :value="selectedKnowledgeBaseId" :options="knowledgeBaseOptions" @update:value="selectKnowledgeBase(String($event))" /></label>
          <label><span>{{ t.search.documentScope }}</span><n-select multiple clearable :value="selectedDocumentNames" :options="documentScopeOptions" :placeholder="documentScopePlaceholder" max-tag-count="responsive" @update:value="selectDocumentScope" /></label>
          <p>{{ t.search.scopeHelp }}</p>
        </div>
        <div class="analysis-toolbar">
          <label><span>{{ t.penetration.target }}</span><n-select v-model:value="targetEntityId" :options="targetOptions" filterable /></label>
          <label><span>{{ t.penetration.type }}</span><n-select v-model:value="analysisType" :options="analysisOptions" /></label>
          <label><span>{{ t.penetration.depth }} · {{ depth }}</span><n-slider v-model:value="depth" :min="1" :max="10" :step="1" /></label>
          <label><span>{{ t.penetration.threshold }} (%)</span><n-input-number v-model:value="threshold" :min="0" :max="100" /></label>
          <n-button type="primary" :disabled="!targetEntityId" :loading="busy === 'penetration'" @click="runPenetration"><template #icon><Play :size="17" /></template>{{ t.penetration.run }}</n-button>
        </div>
        <p class="analysis-availability" :class="{ unavailable: !currentAnalysisAvailable }">{{ analysisAvailability }}</p>
        <div class="analysis-grid">
          <div><FinancialGraph :graph="currentGraph" :include-documents="['document_association', 'citation'].includes(analysisType)" :selected-id="penetration?.root.id ?? targetEntityId" :empty-message="penetrationEmptyMessage" @select="selectedNode = $event" /></div>
          <aside class="path-panel"><h3>{{ t.penetration.summary }}</h3><p>{{ penetration?.summary ?? "选择参数并运行分析。" }}</p>
            <div v-if="penetration" class="compact-metrics"><span v-for="(value, key) in penetration.metrics" :key="key"><strong>{{ value }}</strong>{{ metricLabel(String(key)) }}</span></div>
            <h3>{{ t.penetration.paths }}</h3><ol><li v-for="path in penetration?.paths.slice(0, 10) ?? []" :key="path.relation_ids.join('-')"><span>{{ path.description }}</span><strong>{{ Math.round(path.impact_score * 100) }}%</strong></li></ol>
          </aside>
        </div>
        <div class="evidence-band"><div class="section-heading"><div><h2>{{ t.evidence.title }}</h2><p>{{ t.evidence.subtitle }}</p></div></div><div class="evidence-grid"><article v-for="item in currentEvidence" :key="item.relation_id ?? item.document_id"><strong>{{ item.title }}</strong><p>{{ item.excerpt }}</p></article><p v-if="!currentEvidence.length" class="empty-copy">{{ t.evidence.empty }}</p></div></div>
      </section>

      <section v-else-if="active === 'documents'" class="single-page">
        <div class="section-heading"><div><h2>{{ t.documents.title }}</h2><p>{{ t.documents.subtitle }}</p></div><div class="document-actions"><n-select :value="selectedKnowledgeBaseId" :options="knowledgeBaseOptions" :placeholder="t.documents.knowledgeBase" @update:value="selectKnowledgeBase(String($event))" /><n-button @click="retrievalTestOpen = true"><template #icon><Search :size="17" /></template>{{ t.documents.hitTest }}</n-button><n-upload :show-file-list="false" accept=".pdf,.docx,.html,.htm,.txt,.md" :custom-request="uploadFromNaive"><n-button type="primary" :loading="busy === 'upload'"><template #icon><FileUp :size="17" /></template>{{ t.documents.upload }}</n-button></n-upload></div></div>
        <div class="data-table"><div class="data-row table-head"><span>{{ t.documents.name }}</span><span>{{ t.documents.format }}</span><span>{{ t.documents.parser }}</span><span>{{ t.documents.size }}</span><span></span></div>
          <div v-for="doc in selectedKnowledgeBaseDocuments" :key="doc.name" class="data-row"><span><FileSearch :size="16" />{{ doc.source_name ?? doc.name }}</span><span><n-tag size="small" :bordered="false">{{ doc.source_extension ?? doc.extension }}</n-tag></span><span>{{ doc.parser ?? "builtin" }}</span><span>{{ formatSize(doc.size_bytes) }}</span><span class="row-actions"><n-button quaternary circle size="small" :title="t.documents.chunks" :loading="busy === `chunks:${doc.name}`" @click="openDocumentChunks(doc)"><Eye :size="15" /></n-button><n-button quaternary circle size="small" :title="t.documents.extract" :loading="busy === doc.name" @click="extractDocument(doc.name)"><RefreshCw :size="15" /></n-button><n-button quaternary circle size="small" type="error" :title="t.documents.delete" :loading="busy === doc.name" @click="deleteDocument(doc.name)"><Trash2 :size="15" /></n-button></span></div>
          <p v-if="!selectedKnowledgeBaseDocuments.length" class="empty-copy">{{ t.documents.empty }}</p>
        </div>
      </section>

      <section v-else-if="active === 'retrieval'" class="single-page retrieval-page">
        <div class="section-heading"><div><h2>{{ t.retrieval.title }}</h2><p>{{ t.retrieval.subtitle }}</p></div></div>
        <div class="analytics-metrics"><div><BarChart3 :size="19" /><span><small>{{ t.retrieval.total }}</small><strong>{{ retrievalStats?.total_queries ?? 0 }}</strong></span></div><div><CheckCircle2 :size="19" /><span><small>{{ t.retrieval.successful }}</small><strong>{{ retrievalStats?.successful_queries ?? 0 }}</strong></span></div><div><FileSearch :size="19" /><span><small>{{ t.retrieval.sourced }}</small><strong>{{ retrievalStats?.sourced_queries ?? 0 }}</strong></span></div><div><Activity :size="19" /><span><small>{{ t.retrieval.duration }}</small><strong>{{ retrievalStats?.average_duration_ms ?? 0 }} ms</strong></span></div><div><ThumbsUp :size="19" /><span><small>{{ locale === 'zh' ? '回答反馈' : 'Feedback' }}</small><strong>{{ feedbackStats?.up ?? 0 }} / {{ feedbackStats?.total ?? 0 }}</strong></span></div></div>
        <div class="retrieval-grid">
          <section class="retrieval-panel"><h3>{{ t.retrieval.distribution }}</h3><div v-if="retrievalBackendRows.length" class="backend-list"><div v-for="([name, count]) in retrievalBackendRows" :key="name"><span>{{ retrievalBackendLabel(name) }}</span><strong>{{ count }}</strong></div></div><p v-else class="empty-copy">{{ t.retrieval.empty }}</p></section>
          <section class="retrieval-panel query-log-panel"><h3>{{ t.retrieval.recent }}</h3><div class="query-log table-head"><span>{{ t.retrieval.question }}</span><span>{{ t.retrieval.mode }}</span><span>{{ t.retrieval.backend }}</span><span>{{ t.retrieval.sources }}</span><span>{{ t.retrieval.elapsed }}</span><span>{{ t.retrieval.time }}</span></div><div v-for="item in retrievalStats?.recent_queries ?? []" :key="item.id" class="query-log"><span>{{ item.question }}</span><span>{{ retrievalModeLabel(item.mode) }}</span><span>{{ retrievalBackendLabel(item.backend) }}</span><span>{{ item.source_count }}</span><span>{{ item.duration_ms }} ms</span><span>{{ new Date(item.created_at).toLocaleString() }}</span></div><p v-if="!retrievalStats?.recent_queries.length" class="empty-copy">{{ t.retrieval.empty }}</p></section>
        </div>
      </section>

      <section v-else-if="active === 'datasources'" class="single-page">
        <div class="section-heading"><div><h2>{{ t.datasources.title }}</h2><p>{{ t.datasources.subtitle }}</p></div></div>
        <div class="datasource-catalog">
          <div class="catalog-toolbar"><div><h3>{{ t.datasources.connections }}</h3><p>{{ t.datasources.connectionHelp }}</p></div><div><n-button :loading="busy === 'datasource-test'" @click="testAllConnections"><template #icon><PlugZap :size="16" /></template>{{ t.datasources.testAll }}</n-button><n-button type="primary" :loading="busy === 'datasource-config'" @click="saveDatasourceConfig">{{ t.datasources.batchSave }}</n-button></div></div>
          <div class="datasource-group-grid">
            <section v-for="group in datasourceGroups" :key="group.key" class="source-group">
              <h4>{{ group.title }}</h4>
              <div class="source-card-grid">
                <article v-for="source in group.items" :key="source.key" class="source-config-card" :title="source.detail">
                  <div class="source-card-top"><span class="source-card-icon"><Database v-if="source.key === 'neo4j' || source.key === 'qdrant'" :size="19" /><Network v-else-if="source.key === 'company'" :size="19" /><Activity v-else :size="19" /></span><n-tag size="small" :type="source.status" :bordered="false">{{ source.label }}</n-tag></div>
                  <strong>{{ source.name }}</strong><span class="source-kind">{{ source.kind }}</span><p>{{ source.meta }}</p>
                  <div class="source-card-actions"><n-button text type="primary" @click="openDatasource(source.key, 'edit')"><template #icon><Pencil :size="15" /></template>{{ t.datasources.edit }}</n-button><n-button text @click="openDatasource(source.key, 'details')"><template #icon><Eye :size="15" /></template>{{ t.datasources.details }}</n-button></div>
                </article>
                <article v-for="source in customSourcesFor(group.key)" :key="source.id" class="source-config-card" :title="source.endpoint">
                  <div class="source-card-top"><span class="source-card-icon"><Network v-if="source.type === 'rest'" :size="19" /><Activity v-else :size="19" /></span><n-tag size="small" :type="source.enabled ? 'success' : 'default'" :bordered="false">{{ source.enabled ? t.datasources.enabled : t.datasources.disabled }}</n-tag></div>
                  <strong>{{ source.name }}</strong><span class="source-kind">{{ source.type === 'rest' ? 'REST API' : 'RSS / Atom' }}</span><p>{{ source.endpoint }}</p>
                  <div class="source-card-actions">
                    <n-button text type="primary" @click="openCustomDrawer(source, 'edit')"><template #icon><Pencil :size="15" /></template>{{ t.datasources.edit }}</n-button>
                    <n-button text @click="openCustomDrawer(source, 'details')"><template #icon><Eye :size="15" /></template>{{ t.datasources.details }}</n-button>
                    <n-button text type="error" :loading="busy === `custom-${source.id}`" @click="removeCustomSource(source)"><template #icon><Trash2 :size="15" /></template>{{ t.datasources.delete }}</n-button>
                  </div>
                </article>
                <button v-if="group.key === 'api' || group.key === 'subscription'" type="button" class="source-add-card" @click="openCustomDrawer(null, 'create', group.key === 'api' ? 'rest' : 'rss')">＋ {{ t.datasources.addSource }}</button>
              </div>
            </section>
          </div>
        </div>
        <div class="subsection-title"><h3>{{ t.datasources.inventory }}</h3></div>
        <div class="data-table"><div class="data-row source-row table-head"><span>Name</span><span>{{ t.datasources.type }}</span><span>{{ t.datasources.endpoint }}</span><span>{{ t.datasources.schedule }}</span><span>{{ t.datasources.status }}</span></div>
          <div v-for="source in datasources" :key="source.id" class="data-row source-row"><span><Database :size="16" />{{ source.name }}</span><span>{{ source.type }}</span><span>{{ source.endpoint }}</span><span>{{ source.schedule ?? "-" }}</span><span class="status-text" :class="{ ready: source.enabled }"><i></i>{{ source.enabled ? t.datasources.enabled : t.datasources.disabled }}</span></div>
        </div>
      </section>

      <n-drawer v-model:show="documentChunksOpen" :width="620" placement="right">
        <n-drawer-content :title="documentChunksTitle" closable>
          <div v-if="documentChunks.length" class="document-chunk-list">
            <article v-for="chunk in documentChunks" :key="chunk.id">
              <strong>{{ locale === 'zh' ? '分块' : 'Chunk' }} {{ chunk.chunk_index + 1 }}</strong>
              <pre>{{ chunk.text }}</pre>
            </article>
          </div>
          <p v-else class="empty-copy">{{ t.documents.chunkEmpty }}</p>
        </n-drawer-content>
      </n-drawer>

      <n-drawer v-model:show="datasourceDrawerOpen" :width="480" placement="right">
        <n-drawer-content :title="datasourceDrawerMode === 'edit' ? t.datasources.edit : t.datasources.details" closable>
          <n-alert type="info" :bordered="false" class="drawer-help">{{ t.datasources.connectionHelp }}</n-alert>
          <n-alert v-if="connectionTestResult" :type="connectionTestResult.success ? 'success' : 'error'" class="drawer-test-result" closable @close="connectionTestResult = null">{{ connectionTestResult.message }}</n-alert>
          <n-form label-placement="top" :disabled="datasourceDrawerMode === 'details'" class="drawer-config-form">
            <template v-if="selectedDatasource === 'neo4j'"><n-form-item :label="t.datasources.uri"><n-input v-model:value="datasourceForm.neo4j_uri" /></n-form-item><n-form-item :label="t.datasources.user"><n-input v-model:value="datasourceForm.neo4j_user" /></n-form-item><n-form-item :label="t.datasources.password"><n-input v-model:value="datasourceForm.neo4j_password" type="password" show-password-on="mousedown" :placeholder="savedSecretPlaceholder('neo4j')" /></n-form-item></template>
            <template v-else-if="selectedDatasource === 'qdrant'"><n-form-item :label="t.datasources.uri"><n-input v-model:value="datasourceForm.qdrant_url" /></n-form-item><n-form-item :label="t.datasources.apiKey"><n-input v-model:value="datasourceForm.qdrant_api_key" type="password" show-password-on="mousedown" :placeholder="savedSecretPlaceholder('qdrant')" /></n-form-item></template>
            <template v-else-if="selectedDatasource === 'company'"><n-form-item label="Base URL"><n-input v-model:value="datasourceForm.company_data_api_base" /></n-form-item><n-form-item :label="t.datasources.apiKey"><n-input v-model:value="datasourceForm.company_data_api_key" type="password" show-password-on="mousedown" :placeholder="savedSecretPlaceholder('company')" /></n-form-item></template>
            <template v-else-if="selectedDatasource === 'announcement'"><n-form-item label="Base URL"><n-input v-model:value="datasourceForm.announcement_api_base" /></n-form-item><n-form-item :label="t.datasources.apiKey"><n-input v-model:value="datasourceForm.announcement_api_key" type="password" show-password-on="mousedown" :placeholder="savedSecretPlaceholder('announcement')" /></n-form-item><n-form-item :label="t.datasources.syncSchedule"><n-input v-model:value="datasourceForm.announcement_sync_schedule" :placeholder="t.datasources.schedulePlaceholder" /></n-form-item></template>
            <template v-else><n-form-item :label="t.datasources.rssUrl"><n-input v-model:value="datasourceForm.finance_rss_url" /></n-form-item><n-form-item :label="t.datasources.syncSchedule"><n-input v-model:value="datasourceForm.finance_rss_sync_schedule" :placeholder="t.datasources.schedulePlaceholder" /></n-form-item></template>
          </n-form>
          <template #footer><div class="drawer-actions"><n-button :loading="busy === 'datasource-test-one'" @click="testSelectedDatasource"><template #icon><PlugZap :size="16" /></template>{{ busy === 'datasource-test-one' ? t.datasources.testing : t.datasources.testConnection }}</n-button><n-button v-if="datasourceDrawerMode === 'edit'" type="primary" :loading="busy === 'datasource-config'" @click="saveDatasourceDrawer">{{ t.datasources.save }}</n-button><n-button v-else @click="datasourceDrawerOpen = false">{{ t.datasources.close }}</n-button></div></template>
        </n-drawer-content>
      </n-drawer>

      <n-drawer v-model:show="retrievalTestOpen" :width="560" placement="right">
        <n-drawer-content :title="t.documents.hitTest" closable>
          <n-alert type="info" :bordered="false" class="drawer-help">{{ t.documents.hitTestHelp }}</n-alert>
          <n-input v-model:value="retrievalTestQuestion" type="textarea" :autosize="{ minRows: 2, maxRows: 5 }" :placeholder="t.search.documentPlaceholder" @keydown.ctrl.enter="runRetrievalTest" />
          <div class="drawer-actions" style="margin-top: 12px; justify-content: flex-start;">
            <n-button type="primary" :loading="retrievalTestBusy" @click="runRetrievalTest"><template #icon><Search :size="16" /></template>{{ locale === 'zh' ? '运行命中测试' : 'Run hit test' }}</n-button>
          </div>
          <div v-if="retrievalTestResult" class="retrieval-test-results">
            <p class="hit-backend">{{ locale === 'zh' ? '检索后端' : 'Backend' }}：{{ retrievalTestResult.backend }} · {{ locale === 'zh' ? '命中' : 'Matched' }} {{ retrievalTestResult.results.length }} {{ locale === 'zh' ? '个片段' : 'passages' }}</p>
            <div v-if="retrievalTestResult.results.length" class="document-chunk-list">
              <article v-for="(item, index) in retrievalTestResult.results" :key="index">
                <strong>#{{ index + 1 }} · {{ item.document_name }}</strong>
                <pre>{{ item.text }}</pre>
              </article>
            </div>
            <p v-else class="empty-copy">{{ t.documents.hitTestEmpty }}</p>
          </div>
        </n-drawer-content>
      </n-drawer>

      <n-drawer v-model:show="customDrawerOpen" :width="480" placement="right">
        <n-drawer-content :title="customDrawerTitle" closable>
          <n-alert v-if="customTestResult" :type="customTestResult.success ? 'success' : 'error'" class="drawer-test-result" closable @close="customTestResult = null">{{ customTestResult.message }}</n-alert>
          <n-form label-placement="top" :disabled="customDrawerMode === 'details'" class="drawer-config-form">
            <n-form-item :label="t.datasources.sourceName" required><n-input v-model:value="customForm.name" :maxlength="80" /></n-form-item>
            <n-form-item :label="locale === 'zh' ? '类型' : 'Type'"><n-radio-group v-model:value="customForm.type" :disabled="customDrawerMode === 'edit'"><n-radio value="rest">REST API</n-radio><n-radio value="rss">RSS / Atom</n-radio></n-radio-group></n-form-item>
            <n-form-item :label="customForm.type === 'rss' ? t.datasources.rssUrl : 'Base URL'" required><n-input v-model:value="customForm.endpoint" :placeholder="customForm.type === 'rss' ? 'https://example.com/rss.xml' : 'https://api.example.com/v1'" /></n-form-item>
            <n-form-item :label="t.datasources.apiKey"><n-input v-model:value="customForm.api_key" type="password" show-password-on="mousedown" :placeholder="editingKeyConfigured ? t.datasources.secretSaved : (locale === 'zh' ? '可选' : 'Optional')" /></n-form-item>
            <n-form-item :label="t.datasources.syncSchedule"><n-input v-model:value="customForm.sync_schedule" :placeholder="t.datasources.schedulePlaceholder" /></n-form-item>
            <n-form-item :label="locale === 'zh' ? '启用' : 'Enabled'"><n-switch v-model:value="customForm.enabled" /></n-form-item>
          </n-form>
          <template #footer>
            <div class="drawer-actions">
              <n-button v-if="customDrawerMode !== 'create'" :loading="busy === 'custom-test'" @click="testCustomSource"><template #icon><PlugZap :size="16" /></template>{{ busy === 'custom-test' ? t.datasources.testing : t.datasources.testConnection }}</n-button>
              <n-button v-if="customDrawerMode !== 'details'" type="primary" :loading="busy === 'custom-source'" @click="saveCustomSource">{{ t.datasources.save }}</n-button>
              <n-button v-else @click="customDrawerOpen = false">{{ t.datasources.close }}</n-button>
            </div>
          </template>
        </n-drawer-content>
      </n-drawer>

      <n-modal v-model:show="knowledgeBaseModalOpen" preset="card" :title="editingKnowledgeBaseId ? t.knowledge.edit : t.knowledge.create" class="knowledge-modal">
        <n-form label-placement="top" @submit.prevent="saveKnowledgeBase"><n-form-item :label="t.knowledge.name" required><n-input v-model:value="knowledgeBaseForm.name" maxlength="80" show-count /></n-form-item><n-form-item :label="t.knowledge.description"><n-input v-model:value="knowledgeBaseForm.description" type="textarea" :autosize="{ minRows: 3, maxRows: 5 }" maxlength="300" show-count /></n-form-item><div class="modal-actions"><n-button @click="knowledgeBaseModalOpen = false">{{ locale === 'zh' ? '取消' : 'Cancel' }}</n-button><n-button type="primary" attr-type="submit" :loading="busy === 'knowledge-base'">{{ t.knowledge.save }}</n-button></div></n-form>
      </n-modal>

      <section v-if="active === 'settings'" class="single-page">
        <SystemSettingsPanel :storage="storage" @refreshed="refresh" />
      </section>
    </main>
  </div>
  </n-message-provider>
  </n-config-provider>
</template>
