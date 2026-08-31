/** KnowledgeRAG Engine v1 HTTP 客户端：统一 URL、JSON 解析和后端错误翻译。 */
import type {
  DashboardSummary,
  DataSourceConnectionTestResult,
  DataSourceConfig,
  CustomDataSource,
  CustomDataSourceInput,
  AnswerFeedbackStats,
  RetrievalPreview,
  DocumentRAGResponse,
  DocumentChunkInfo,
  DocumentInfo,
  FinancialGraph,
  EntityLookupResponse,
  IngestionResult,
  KnowledgeBase,
  KnowledgeBaseInput,
  ManualFinancialRecord,
  PenetrationResponse,
  QAResponse,
  RuntimeDataSourceConfig,
  RuntimeDataSourceConfigUpdate,
  RuntimeModelConfig,
  RuntimeModelConfigUpdate,
  RetrievalAnalytics,
  ModelConnectionTestResult,
  StorageStatus,
  EntityAliasRule,
  EntityAliasRuleInput,
  RelationMappingRule,
  RelationMappingRuleInput,
  RiskRule,
  RiskRuleInput,
  SystemOperationResult,
  SystemRuleConfiguration,
} from "../types/api";

const API_BASE = "/api/v1";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  // 所有调用都在此检查 HTTP 状态，业务组件只需处理 Error.message。
  const response = await fetch(`${API_BASE}${path}`, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null;
    if (typeof body?.detail === "string") throw new Error(body.detail);
    if (Array.isArray(body?.detail)) {
      const detail = body.detail.map((item) => {
        if (!item || typeof item !== "object") return "请求参数无效";
        const issue = item as { loc?: unknown; msg?: unknown };
        const location = Array.isArray(issue.loc) ? issue.loc.slice(1).join(".") : "";
        const reason = typeof issue.msg === "string" ? issue.msg : "参数无效";
        return location ? `${location}：${reason}` : reason;
      }).join("；");
      throw new Error(`参数校验失败：${detail}`);
    }
    throw new Error(`请求失败：HTTP ${response.status}`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  // 只读概览接口。
  dashboard: () => request<DashboardSummary>("/dashboard"),
  graph: (knowledgeBaseId?: string, documentNames: string[] = []) => {
    const params = new URLSearchParams();
    if (knowledgeBaseId) params.set("knowledge_base_id", knowledgeBaseId);
    documentNames.forEach((name) => params.append("document_name", name));
    const query = params.toString();
    return request<FinancialGraph>(`/graph${query ? `?${query}` : ""}`);
  },
  documents: () => request<DocumentInfo[]>("/documents"),
  documentChunks: (name: string) => request<DocumentChunkInfo[]>(`/documents/${encodeURIComponent(name)}/chunks`),
  knowledgeBases: () => request<KnowledgeBase[]>("/knowledge-bases"),
  createKnowledgeBase: (payload: KnowledgeBaseInput) => request<KnowledgeBase>("/knowledge-bases", jsonRequest("POST", payload)),
  updateKnowledgeBase: (id: string, payload: KnowledgeBaseInput) => request<KnowledgeBase>(`/knowledge-bases/${encodeURIComponent(id)}`, jsonRequest("PUT", payload)),
  deleteKnowledgeBase: (id: string) => request<void>(`/knowledge-bases/${encodeURIComponent(id)}`, { method: "DELETE" }),
  retrievalAnalytics: () => request<RetrievalAnalytics>("/retrieval-analytics"),
  datasources: () => request<DataSourceConfig[]>("/datasources"),
  datasourceConfig: () => request<RuntimeDataSourceConfig>("/datasources/config"),
  updateDatasourceConfig: (payload: RuntimeDataSourceConfigUpdate) => request<RuntimeDataSourceConfig>("/datasources/config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }),
  testDatasource: (payload: { source_id: string; endpoint: string; username?: string | null; secret?: string | null }) => request<DataSourceConnectionTestResult>("/datasources/test", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }),
  customDatasources: () => request<CustomDataSource[]>("/datasources/custom"),
  createCustomDatasource: (payload: CustomDataSourceInput) => request<CustomDataSource>("/datasources/custom", jsonRequest("POST", payload)),
  updateCustomDatasource: (id: string, payload: CustomDataSourceInput) => request<CustomDataSource>(`/datasources/custom/${encodeURIComponent(id)}`, jsonRequest("PUT", payload)),
  deleteCustomDatasource: (id: string) => request<void>(`/datasources/custom/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testCustomDatasource: (id: string) => request<DataSourceConnectionTestResult>(`/datasources/custom/${encodeURIComponent(id)}/test`, { method: "POST" }),
  modelConfig: () => request<RuntimeModelConfig>("/settings/model"),
  updateModelConfig: (payload: RuntimeModelConfigUpdate) => request<RuntimeModelConfig>("/settings/model", jsonRequest("PUT", payload)),
  testModel: (payload: { provider: "ollama" | "third_party"; api_base: string; api_key?: string | null; chat_model?: string; embedding_model?: string }) => request<ModelConnectionTestResult>("/settings/model/test", jsonRequest("POST", payload)),
  storageStatus: () => request<StorageStatus[]>("/storage/status"),
  qa: (question: string) => request<QAResponse>("/qa", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  }),
  documentRag: (question: string, knowledgeBaseId = "default", documentNames: string[] = []) => request<DocumentRAGResponse>("/rag/qa", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, knowledge_base_id: knowledgeBaseId, document_names: documentNames }),
  }),
  retrievalTest: (question: string, knowledgeBaseId = "default", documentNames: string[] = []) => request<RetrievalPreview>("/rag/retrieval-test", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, knowledge_base_id: knowledgeBaseId, document_names: documentNames }),
  }),
  recordFeedback: (rating: "up" | "down", question: string, mode: string) => request<AnswerFeedbackStats>("/retrieval-analytics/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rating, question, mode }),
  }),
  feedbackStats: () => request<AnswerFeedbackStats>("/retrieval-analytics/feedback"),
  lookupEntity: (name: string) => request<EntityLookupResponse>("/entities/lookup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  }),
  addManualRecord: (record: ManualFinancialRecord) => request<QAResponse>("/records/manual", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(record),
  }),
  penetrate: (payload: {
    entity_id: string;
    analysis_type: string;
    depth: number;
    threshold: number;
    shock_simulation: boolean;
    knowledge_base_id?: string | null;
    document_names?: string[];
  }) => request<PenetrationResponse>("/analysis/penetration", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }),
  upload: (file: File, knowledgeBaseId = "default") => {
    // 文件上传必须使用 FormData，浏览器会自动生成 multipart boundary。
    const body = new FormData();
    body.append("file", file);
    body.append("knowledge_base_id", knowledgeBaseId);
    return request<IngestionResult>("/documents/upload", { method: "POST", body });
  },
  extract: (name: string) => request<IngestionResult>(`/documents/${encodeURIComponent(name)}/extract`, { method: "POST" }),
  deleteDocument: (name: string) => request<{ deleted: string[] }>(`/documents/${encodeURIComponent(name)}`, { method: "DELETE" }),
  systemRules: () => request<SystemRuleConfiguration>("/settings/rules"),
  createEntityAlias: (payload: EntityAliasRuleInput) => request<EntityAliasRule>("/settings/entity-aliases", jsonRequest("POST", payload)),
  updateEntityAlias: (id: string, payload: EntityAliasRuleInput) => request<EntityAliasRule>(`/settings/entity-aliases/${encodeURIComponent(id)}`, jsonRequest("PUT", payload)),
  deleteEntityAlias: (id: string) => request<void>(`/settings/entity-aliases/${encodeURIComponent(id)}`, { method: "DELETE" }),
  createRelationMapping: (payload: RelationMappingRuleInput) => request<RelationMappingRule>("/settings/relation-mappings", jsonRequest("POST", payload)),
  updateRelationMapping: (id: string, payload: RelationMappingRuleInput) => request<RelationMappingRule>(`/settings/relation-mappings/${encodeURIComponent(id)}`, jsonRequest("PUT", payload)),
  deleteRelationMapping: (id: string) => request<void>(`/settings/relation-mappings/${encodeURIComponent(id)}`, { method: "DELETE" }),
  createRiskRule: (payload: RiskRuleInput) => request<RiskRule>("/settings/risk-rules", jsonRequest("POST", payload)),
  updateRiskRule: (id: string, payload: RiskRuleInput) => request<RiskRule>(`/settings/risk-rules/${encodeURIComponent(id)}`, jsonRequest("PUT", payload)),
  deleteRiskRule: (id: string) => request<void>(`/settings/risk-rules/${encodeURIComponent(id)}`, { method: "DELETE" }),
  reloadSystemRules: () => request<SystemOperationResult>("/settings/reload-rules", { method: "POST" }),
};

function jsonRequest(method: "POST" | "PUT", payload: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}
