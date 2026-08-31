/** 前后端共享的数据契约；字段名称与 FastAPI Pydantic 响应保持一致。 */
export type EntityType = "Company" | "Person" | "Product" | "Industry" | "Document" | "Event";

/** 图谱节点。 */
export interface FinancialEntity {
  id: string;
  name: string;
  type: EntityType;
  code?: string | null;
  risk_level: "normal" | "medium" | "high" | string;
  tags: string[];
  properties: Record<string, unknown>;
}

/** 带证据和权重的有向图谱边。 */
export interface FinancialRelation {
  id: string;
  source: string;
  target: string;
  type: string;
  label: string;
  weight?: number | null;
  confidence: number;
  effective_date?: string | null;
  expiry_date?: string | null;
  source_doc_id: string;
  evidence: string;
}

/** Cytoscape 和业务页面共同使用的图数据。 */
export interface FinancialGraph {
  nodes: FinancialEntity[];
  edges: FinancialRelation[];
}

/** 右侧证据链中的来源记录。 */
export interface EvidenceItem {
  document_id: string;
  title: string;
  path?: string | null;
  excerpt: string;
  relation_id?: string | null;
  /** 行内引用序号，与回答正文中的 [N] 标记一一对应，从 1 开始。 */
  index?: number | null;
}

/** 顶部统计条数据。 */
export interface DashboardSummary {
  documents: number;
  entities: number;
  relations: number;
  high_risk_entities: number;
  knowledge_chunks: number;
  graph_storage: string;
  vector_storage: string;
  last_updated_at?: string | null;
}

/** 可信问答结果。 */
export interface QAResponse {
  answer: string;
  graph: FinancialGraph;
  evidence: EvidenceItem[];
  trace: string[];
  unresolved_entity?: string | null;
}

/** 基础 RAG 文档问答结果；来源均为检索到的真实文档片段。 */
export interface DocumentRAGResponse {
  answer: string;
  sources: EvidenceItem[];
  trace: string[];
  retrieval_backend: string;
  generation_backend: string;
}

/** 自动查找未入图实体的结果。 */
export interface EntityLookupResponse {
  status: string;
  message: string;
  entity?: FinancialEntity | null;
  graph: FinancialGraph;
  ingestion?: IngestionResult | null;
}

/** 前端手工补录的带来源金融关系。 */
export interface ManualFinancialRecord {
  entity_name: string;
  entity_code?: string | null;
  counterparty_name?: string | null;
  relation_direction: "incoming" | "outgoing";
  relation_type: string;
  relation_label?: string | null;
  weight?: number | null;
  source_title: string;
  source_url?: string | null;
  evidence: string;
}

/** 一条多跳影响路径。 */
export interface ImpactPath {
  entity_ids: string[];
  relation_ids: string[];
  impact_score: number;
  description: string;
}

/** 多跳知识关联分析的完整响应。 */
export interface PenetrationResponse {
  root: FinancialEntity;
  graph: FinancialGraph;
  paths: ImpactPath[];
  metrics: Record<string, number | string>;
  summary: string;
  evidence: EvidenceItem[];
}

/** 文档中心列表项。 */
export interface DocumentInfo {
  name: string;
  size_bytes: number;
  modified_at: string;
  extension: string;
  source_name?: string | null;
  source_extension?: string | null;
  parser?: string | null;
  knowledge_base_id: string;
}

/** 一个可独立管理和检索的知识库。 */
export interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  document_count: number;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeBaseInput {
  name: string;
  description: string;
}

/** 一次真实检索请求的运行记录。 */
export interface RetrievalEvent {
  id: string;
  question: string;
  mode: string;
  backend: string;
  source_count: number;
  duration_ms: number;
  success: boolean;
  created_at: string;
}

/** 由真实问答日志聚合的检索分析数据。 */
export interface RetrievalAnalytics {
  total_queries: number;
  successful_queries: number;
  sourced_queries: number;
  average_duration_ms: number;
  mode_counts: Record<string, number>;
  backend_counts: Record<string, number>;
  recent_queries: RetrievalEvent[];
}

/** 已接入数据源列表项。 */
export interface DataSourceConfig {
  id: string;
  name: string;
  type: string;
  endpoint: string;
  enabled: boolean;
  schedule?: string | null;
  last_sync_at?: string | null;
  status: string;
}

/** 用户自由添加的第三方数据源（密钥只回传是否已配置）。 */
export interface CustomDataSource {
  id: string;
  name: string;
  type: "rest" | "rss";
  endpoint: string;
  sync_schedule?: string | null;
  enabled: boolean;
  api_key_configured: boolean;
  created_at: string;
  updated_at: string;
}

/** 创建/更新自定义数据源的负载；更新时 api_key 留空表示保留原值。 */
export interface CustomDataSourceInput {
  name: string;
  type: "rest" | "rss";
  endpoint: string;
  sync_schedule?: string | null;
  enabled: boolean;
  api_key?: string | null;
}

/** 命中测试返回的单条检索片段（只跑检索链路，不调用回答模型）。 */
export interface RetrievalPreviewItem {
  document_name: string;
  text: string;
  path?: string | null;
}

export interface RetrievalPreview {
  backend: string;
  results: RetrievalPreviewItem[];
}

/** 回答反馈聚合统计。 */
export interface AnswerFeedbackStats {
  up: number;
  down: number;
  total: number;
}

/** 后端脱敏后返回的数据源配置。 */
export interface RuntimeDataSourceConfig {
  neo4j_uri: string;
  neo4j_user: string;
  neo4j_password_configured: boolean;
  qdrant_url: string;
  qdrant_api_key_configured: boolean;
  company_data_api_base: string;
  company_data_api_key_configured: boolean;
  announcement_api_base: string;
  announcement_api_key_configured: boolean;
  announcement_sync_schedule: string;
  finance_rss_url: string;
  finance_rss_sync_schedule: string;
}

/** 允许从前端保存的数据源字段。 */
export interface RuntimeDataSourceConfigUpdate {
  neo4j_uri: string;
  neo4j_user: string;
  neo4j_password?: string | null;
  qdrant_url: string;
  qdrant_api_key?: string | null;
  company_data_api_base: string;
  company_data_api_key?: string | null;
  announcement_api_base: string;
  announcement_api_key?: string | null;
  announcement_sync_schedule: string;
  finance_rss_url: string;
  finance_rss_sync_schedule: string;
}

/** 单个数据源连接测试结果。 */
export interface DataSourceConnectionTestResult {
  source_id: string;
  success: boolean;
  message: string;
  tested_at: string;
}

export type ModelProvider = "ollama" | "third_party";

/** 本地与第三方模型的脱敏运行配置。 */
export interface RuntimeModelConfig {
  provider: ModelProvider;
  ollama_api_base: string;
  ollama_chat_model: string;
  ollama_embedding_model: string;
  third_party_api_base: string;
  third_party_chat_model: string;
  third_party_api_key_configured: boolean;
}

/** 系统设置页可保存的模型字段。 */
export interface RuntimeModelConfigUpdate {
  provider: ModelProvider;
  ollama_api_base: string;
  ollama_chat_model: string;
  ollama_embedding_model: string;
  third_party_api_base: string;
  third_party_api_key?: string | null;
  third_party_chat_model: string;
}

/** 模型连接测试及第三方接口动态发现结果。 */
export interface ModelConnectionTestResult {
  success: boolean;
  message: string;
  tested_at: string;
  available_models: string[];
  resolved_api_base: string;
}

/** Neo4j、Qdrant 等存储服务实时状态。 */
export interface StorageStatus {
  service: string;
  configured: boolean;
  available: boolean;
  endpoint: string;
  detail: string;
}

/** 文档解析入图统计。 */
export interface IngestionResult {
  document_name: string;
  entities_created: number;
  relations_created: number;
  status: string;
  rag_chunks_indexed: number;
  rag_backend: string;
  /** LangGraph 入库工作流各节点的可观测产出。 */
  trace?: string[];
}

export interface DocumentChunkInfo {
  id: string;
  document_name: string;
  chunk_index: number;
  text: string;
  knowledge_base_id: string;
}

export type RelationType = "HOLDS_SHARE" | "SUPPLIES_TO" | "CUSTOMER_OF" | "GUARANTEE_FOR" | "EMPLOYED_BY" | "COMPETES_WITH" | "OWNS" | "MENTIONS";

export interface EntityAliasRule {
  id: string;
  canonical_name: string;
  aliases: string[];
  enabled: boolean;
}

export type EntityAliasRuleInput = Omit<EntityAliasRule, "id">;

export interface RelationMappingRule {
  id: string;
  phrase: string;
  relation_type: RelationType;
  direction: "forward" | "reverse";
  label?: string | null;
  enabled: boolean;
}

export type RelationMappingRuleInput = Omit<RelationMappingRule, "id">;

export interface RiskRule {
  id: string;
  name: string;
  relation_type?: RelationType | null;
  metric: "weight" | "confidence" | "relation_count";
  operator: "gt" | "gte" | "lt" | "lte" | "eq";
  threshold: number;
  risk_level: "medium" | "high";
  enabled: boolean;
}

export type RiskRuleInput = Omit<RiskRule, "id">;

export interface SystemRuleConfiguration {
  entity_aliases: EntityAliasRule[];
  relation_mappings: RelationMappingRule[];
  risk_rules: RiskRule[];
}

export interface SystemOperationResult {
  success: boolean;
  message: string;
  nodes_updated: number;
  edges_updated: number;
}
