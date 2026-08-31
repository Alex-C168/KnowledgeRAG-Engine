"""领域知识图谱模型及 KnowledgeRAG Engine v1 API 的请求响应结构。"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class EntityType(str, Enum):
    """知识图谱支持的实体类别。"""
    company = "Company"
    person = "Person"
    product = "Product"
    industry = "Industry"
    document = "Document"
    event = "Event"


class RelationType(str, Enum):
    """系统可验证和穿透的业务关系类别。"""
    holds_share = "HOLDS_SHARE"
    supplies_to = "SUPPLIES_TO"
    customer_of = "CUSTOMER_OF"
    guarantee_for = "GUARANTEE_FOR"
    employed_by = "EMPLOYED_BY"
    competes_with = "COMPETES_WITH"
    owns = "OWNS"
    mentions = "MENTIONS"


class FinancialEntity(BaseModel):
    """企业、人物、产品等图节点及其风险属性。"""
    id: str
    name: str
    type: EntityType
    code: str | None = None
    risk_level: str = "normal"
    tags: list[str] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)


class FinancialRelation(BaseModel):
    """两个实体之间带权重、来源文档和原文证据的有向关系。"""
    id: str
    source: str
    target: str
    type: RelationType
    label: str
    weight: float | None = None
    confidence: float = 1.0
    effective_date: str | None = None
    expiry_date: str | None = None
    source_doc_id: str
    evidence: str


class EvidenceItem(BaseModel):
    """前端证据链中展示的一条可回溯原文。"""
    document_id: str
    title: str
    path: str | None = None
    excerpt: str
    relation_id: str | None = None
    # 行内引用序号：与回答正文中的 [N] 标记一一对应，从 1 开始。
    index: int | None = None


class FinancialGraph(BaseModel):
    """可直接交给前端 Cytoscape 渲染的节点与边集合。"""
    nodes: list[FinancialEntity] = Field(default_factory=list)
    edges: list[FinancialRelation] = Field(default_factory=list)


class DashboardSummary(BaseModel):
    """首页统计条需要的聚合指标。"""
    documents: int
    entities: int
    relations: int
    high_risk_entities: int
    knowledge_chunks: int = 0
    graph_storage: str
    vector_storage: str
    last_updated_at: datetime | None = None


class PenetrationRequest(BaseModel):
    """通用知识分析参数，包括目标、分析模式、深度和关联强度阈值。"""
    entity_id: str
    analysis_type: str = "equity"
    depth: int = Field(default=3, ge=1, le=10)
    threshold: float = Field(default=0, ge=0, le=100)
    shock_simulation: bool = False
    knowledge_base_id: str | None = Field(default=None, min_length=1, max_length=100)
    document_names: list[str] = Field(default_factory=list, max_length=100)


class ImpactPath(BaseModel):
    """一次多跳遍历得到的实体链、关系链与影响分数。"""
    entity_ids: list[str]
    relation_ids: list[str]
    impact_score: float
    description: str


class PenetrationResponse(BaseModel):
    """穿透结果：子图、路径、指标、摘要和证据。"""
    root: FinancialEntity
    graph: FinancialGraph
    paths: list[ImpactPath]
    metrics: dict[str, float | int | str]
    summary: str
    evidence: list[EvidenceItem]


class FinancialQARequest(BaseModel):
    """金融问答请求。"""
    question: str = Field(min_length=1, max_length=4000)


class FinancialQAResponse(BaseModel):
    """金融问答结果，答案必须与图谱子图和证据链一起返回。"""
    answer: str
    graph: FinancialGraph
    evidence: list[EvidenceItem]
    trace: list[str]
    unresolved_entity: str | None = None


class EntityLookupRequest(BaseModel):
    """按名称在已上传文档中查找实体的请求。"""
    name: str = Field(min_length=2, max_length=100)


class EntityLookupResponse(BaseModel):
    """实体查找或自动入图的结果。"""
    status: str
    message: str
    entity: FinancialEntity | None = None
    graph: FinancialGraph = Field(default_factory=FinancialGraph)
    ingestion: IngestionResult | None = None


class ManualFinancialRecord(BaseModel):
    """用户从前端手动补充的一条带来源金融关系。"""
    entity_name: str = Field(min_length=2, max_length=100)
    entity_code: str | None = Field(default=None, max_length=30)
    counterparty_name: str | None = Field(default=None, max_length=100)
    relation_direction: str = Field(default="incoming", pattern="^(incoming|outgoing)$")
    relation_type: RelationType = RelationType.supplies_to
    relation_label: str | None = Field(default=None, max_length=40)
    weight: float | None = Field(default=None, ge=0, le=100)
    source_title: str = Field(min_length=2, max_length=200)
    source_url: str | None = Field(default=None, max_length=1000)
    evidence: str = Field(min_length=5, max_length=4000)


class DataSourceConfig(BaseModel):
    """数据源清单中的展示状态。"""
    id: str
    name: str
    type: str
    endpoint: str
    enabled: bool
    schedule: str | None = None
    last_sync_at: datetime | None = None
    status: str = "idle"


class CustomDataSource(BaseModel):
    """用户自由添加的第三方数据源；密钥只回传是否已配置。"""
    id: str
    name: str
    type: Literal["rest", "rss"]
    endpoint: str
    sync_schedule: str | None = None
    enabled: bool = True
    api_key_configured: bool = False
    created_at: datetime
    updated_at: datetime


class CustomDataSourceInput(BaseModel):
    """创建/更新自定义数据源的负载；更新时 api_key 留空表示保留原值。"""
    name: str = Field(min_length=1, max_length=80)
    type: Literal["rest", "rss"] = "rest"
    endpoint: str = Field(min_length=1, max_length=1000)
    sync_schedule: str | None = Field(default=None, max_length=100)
    enabled: bool = True
    api_key: str | None = Field(default=None, max_length=500)


class RuntimeDataSourceConfig(BaseModel):
    """返回前端的脱敏连接配置，只暴露密钥是否已配置。"""
    neo4j_uri: str
    neo4j_user: str
    neo4j_password_configured: bool
    qdrant_url: str
    qdrant_api_key_configured: bool
    company_data_api_base: str
    company_data_api_key_configured: bool
    announcement_api_base: str
    announcement_api_key_configured: bool
    announcement_sync_schedule: str
    finance_rss_url: str
    finance_rss_sync_schedule: str


class RuntimeDataSourceConfigUpdate(BaseModel):
    """前端可更新的数据源字段；可选密钥为空时保留服务器原值。"""
    neo4j_uri: str = Field(min_length=1, max_length=500)
    neo4j_user: str = Field(min_length=1, max_length=200)
    neo4j_password: str | None = Field(default=None, max_length=1000)
    qdrant_url: str = Field(min_length=1, max_length=500)
    qdrant_api_key: str | None = Field(default=None, max_length=2000)
    company_data_api_base: str = Field(default="", max_length=1000)
    company_data_api_key: str | None = Field(default=None, max_length=2000)
    announcement_api_base: str = Field(default="", max_length=1000)
    announcement_api_key: str | None = Field(default=None, max_length=2000)
    announcement_sync_schedule: str = Field(default="", max_length=100)
    finance_rss_url: str = Field(default="", max_length=1000)
    finance_rss_sync_schedule: str = Field(default="", max_length=100)

    @field_validator("*", mode="before")
    @classmethod
    def reject_multiline_env_values(cls, value):
        """拒绝换行符，防止一个表单字段破坏 .env 文件结构。"""
        if isinstance(value, str) and ("\n" in value or "\r" in value):
            raise ValueError("连接配置不能包含换行符")
        return value


class DataSourceConnectionTestRequest(BaseModel):
    """单个数据源的即时连通性测试参数。"""
    source_id: Literal["neo4j", "qdrant", "company", "announcement", "rss"]
    endpoint: str = Field(min_length=1, max_length=1000)
    username: str | None = Field(default=None, max_length=200)
    secret: str | None = Field(default=None, max_length=2000)


class DataSourceConnectionTestResult(BaseModel):
    """连接测试结果及测试时间。"""
    source_id: str
    success: bool
    message: str
    tested_at: datetime


class RuntimeModelConfig(BaseModel):
    """系统设置页使用的脱敏模型配置，同时保留本地和第三方参数。"""
    provider: Literal["ollama", "third_party"]
    ollama_api_base: str
    ollama_chat_model: str
    ollama_embedding_model: str
    third_party_api_base: str
    third_party_chat_model: str
    third_party_api_key_configured: bool


class RuntimeModelConfigUpdate(BaseModel):
    """允许从前端切换的模型配置；第三方密钥为空时保留原值。"""
    provider: Literal["ollama", "third_party"] = "ollama"
    ollama_api_base: str = Field(min_length=1, max_length=1000)
    ollama_chat_model: str = Field(min_length=1, max_length=200)
    ollama_embedding_model: str = Field(min_length=1, max_length=200)
    third_party_api_base: str = Field(default="", max_length=1000)
    third_party_api_key: str | None = Field(default=None, max_length=4000)
    third_party_chat_model: str = Field(default="", max_length=200)

    @field_validator("*", mode="before")
    @classmethod
    def reject_multiline_model_values(cls, value):
        """阻止表单值通过换行破坏 .env 文件结构。"""
        if isinstance(value, str) and ("\n" in value or "\r" in value):
            raise ValueError("模型配置不能包含换行符")
        return value


class ModelConnectionTestRequest(BaseModel):
    """在保存前测试本地或第三方 OpenAI 兼容模型端点。"""
    provider: Literal["ollama", "third_party"]
    api_base: str = Field(min_length=1, max_length=1000)
    api_key: str | None = Field(default=None, max_length=4000)
    chat_model: str = Field(default="", max_length=200)
    embedding_model: str = Field(default="", max_length=200)


class ModelConnectionTestResult(BaseModel):
    """模型服务测试结果；第三方测试同时返回动态发现的模型清单。"""
    success: bool
    message: str
    tested_at: datetime
    available_models: list[str] = Field(default_factory=list)
    resolved_api_base: str = ""


class StorageStatus(BaseModel):
    """系统设置页展示的持久化服务健康状态。"""
    service: str
    configured: bool
    available: bool
    endpoint: str
    detail: str


class EntityAliasRule(BaseModel):
    """把多个历史名称、简称或外文名归并到一个规范实体名称。"""
    id: str
    canonical_name: str
    aliases: list[str] = Field(default_factory=list)
    enabled: bool = True


class EntityAliasRuleInput(BaseModel):
    """实体别名规则新增或更新表单。"""
    canonical_name: str = Field(min_length=2, max_length=100)
    aliases: list[str] = Field(min_length=1, max_length=30)
    enabled: bool = True

    @field_validator("aliases")
    @classmethod
    def clean_aliases(cls, values: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if not cleaned:
            raise ValueError("至少需要一个有效别名")
        return cleaned


class RelationMappingRule(BaseModel):
    """把文档中的业务短语映射为标准图谱关系。"""
    id: str
    phrase: str
    relation_type: RelationType
    direction: Literal["forward", "reverse"] = "forward"
    label: str | None = None
    enabled: bool = True


class RelationMappingRuleInput(BaseModel):
    """关系短语映射规则新增或更新表单。"""
    phrase: str = Field(min_length=1, max_length=40)
    relation_type: RelationType
    direction: Literal["forward", "reverse"] = "forward"
    label: str | None = Field(default=None, max_length=40)
    enabled: bool = True


class RiskRule(BaseModel):
    """基于关系权重、置信度或数量提升关联实体风险等级。"""
    id: str
    name: str
    relation_type: RelationType | None = None
    metric: Literal["weight", "confidence", "relation_count"]
    operator: Literal["gt", "gte", "lt", "lte", "eq"] = "gte"
    threshold: float
    risk_level: Literal["medium", "high"] = "high"
    enabled: bool = True


class RiskRuleInput(BaseModel):
    """金融风险规则新增或更新表单。"""
    name: str = Field(min_length=2, max_length=80)
    relation_type: RelationType | None = None
    metric: Literal["weight", "confidence", "relation_count"]
    operator: Literal["gt", "gte", "lt", "lte", "eq"] = "gte"
    threshold: float = Field(ge=0)
    risk_level: Literal["medium", "high"] = "high"
    enabled: bool = True


class SystemRuleConfiguration(BaseModel):
    """系统设置页一次加载的全部可配置业务规则。"""
    entity_aliases: list[EntityAliasRule] = Field(default_factory=list)
    relation_mappings: list[RelationMappingRule] = Field(default_factory=list)
    risk_rules: list[RiskRule] = Field(default_factory=list)


class SystemOperationResult(BaseModel):
    """重新检测或重新应用规则后的统一结果。"""
    success: bool
    message: str
    nodes_updated: int = 0
    edges_updated: int = 0


class IngestionResult(BaseModel):
    """文档解析入图后新增实体和关系的统计结果。"""
    document_name: str
    entities_created: int
    relations_created: int
    status: str
    rag_chunks_indexed: int = 0
    rag_backend: str = "local"
    # LangGraph 入库工作流各节点的可观测产出。
    trace: list[str] = Field(default_factory=list)


class DocumentRAGResponse(BaseModel):
    """基础 RAG 文档问答结果，来源只返回真实命中的原文片段。"""
    answer: str
    sources: list[EvidenceItem] = Field(default_factory=list)
    trace: list[str] = Field(default_factory=list)
    retrieval_backend: str = "local"
    generation_backend: str = "extractive"


class RetrievalPreviewItem(BaseModel):
    """命中测试返回的单条检索片段。"""
    document_name: str
    text: str
    path: str | None = None


class RetrievalPreviewResponse(BaseModel):
    """命中测试结果：只跑检索链路，不调用回答模型。"""
    backend: str
    results: list[RetrievalPreviewItem] = Field(default_factory=list)


class AnswerFeedbackInput(BaseModel):
    """用户对一次回答的反馈；mode 为 graph 或 document。"""
    rating: Literal["up", "down"]
    question: str = Field(default="", max_length=4000)
    mode: str = Field(default="", max_length=20)


class AnswerFeedbackStats(BaseModel):
    """回答反馈聚合统计。"""
    up: int = 0
    down: int = 0
    total: int = 0


class DocumentChunkInfo(BaseModel):
    """文档中心用于核对解析结果的单个可检索分块。"""
    id: str
    document_name: str
    chunk_index: int
    text: str
    knowledge_base_id: str = "default"


class DocumentRAGRequest(BaseModel):
    """指定知识库的文档问答请求。"""
    question: str = Field(min_length=1, max_length=4000)
    knowledge_base_id: str = Field(default="default", min_length=1, max_length=100)
    document_names: list[str] = Field(default_factory=list, max_length=100)


class KnowledgeBaseInput(BaseModel):
    """知识库创建与编辑表单。"""
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=300)


class KnowledgeBase(BaseModel):
    """知识库元数据和实时文档数量。"""
    id: str
    name: str
    description: str = ""
    document_count: int = 0
    created_at: datetime
    updated_at: datetime


class RetrievalEvent(BaseModel):
    """一次真实问答检索事件。"""
    id: str
    question: str
    mode: str
    backend: str
    source_count: int
    duration_ms: int
    success: bool
    created_at: datetime


class RetrievalAnalytics(BaseModel):
    """检索日志聚合指标。"""
    total_queries: int
    successful_queries: int
    sourced_queries: int
    average_duration_ms: int
    mode_counts: dict[str, int] = Field(default_factory=dict)
    backend_counts: dict[str, int] = Field(default_factory=dict)
    recent_queries: list[RetrievalEvent] = Field(default_factory=list)
