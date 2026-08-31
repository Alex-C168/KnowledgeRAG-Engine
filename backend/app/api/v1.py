"""KnowledgeRAG Engine v1 API：知识库、文档 RAG、图谱查询和运行配置。"""

import json
import threading
from time import perf_counter
from typing import Callable, TypeVar, cast

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from backend.app.core.config import Settings, get_settings
from backend.app.models.financial import (
    AnswerFeedbackInput,
    AnswerFeedbackStats,
    DashboardSummary,
    DataSourceConnectionTestRequest,
    DataSourceConnectionTestResult,
    DataSourceConfig,
    CustomDataSource,
    CustomDataSourceInput,
    DocumentChunkInfo,
    DocumentRAGRequest,
    DocumentRAGResponse,
    EntityAliasRule,
    EntityAliasRuleInput,
    EntityLookupRequest,
    EntityLookupResponse,
    FinancialGraph,
    FinancialQARequest,
    FinancialQAResponse,
    IngestionResult,
    KnowledgeBase,
    KnowledgeBaseInput,
    ManualFinancialRecord,
    ModelConnectionTestRequest,
    ModelConnectionTestResult,
    PenetrationRequest,
    PenetrationResponse,
    RetrievalPreviewResponse,
    RuntimeDataSourceConfig,
    RuntimeDataSourceConfigUpdate,
    RuntimeModelConfig,
    RuntimeModelConfigUpdate,
    RelationMappingRule,
    RelationMappingRuleInput,
    RetrievalAnalytics,
    RiskRule,
    RiskRuleInput,
    StorageStatus,
    SystemOperationResult,
    SystemRuleConfiguration,
)
from backend.app.models.documents import DeleteDocumentResponse, DocumentInfo
from backend.app.services.custom_data_source_service import CustomDataSourceService
from backend.app.services.document_service import DocumentService
from backend.app.services.document_rag_service import DocumentRAGService
from backend.app.services.financial_graph_service import FinancialGraphService
from backend.app.services.ingestion_workflow import DocumentIngestionWorkflow
from backend.app.services.knowledge_base_service import KnowledgeBaseService
from backend.app.services.model_config_service import ModelConfigService
from backend.app.services.retrieval_analytics_service import RetrievalAnalyticsService
from backend.app.services.runtime_config_service import RuntimeConfigService
from backend.app.services.system_rule_service import SystemRuleService

router = APIRouter(prefix="/api/v1", tags=["KnowledgeRAG Engine"])

_ServiceT = TypeVar("_ServiceT")
_service_singletons: dict[str, object] = {}
_service_lock = threading.Lock()


def _shared_service(key: str, build: Callable[[], _ServiceT]) -> _ServiceT:
    """进程级服务单例：有状态服务的锁、缓存和 Neo4j 镜像必须跨请求复用，不能每请求重建。"""
    with _service_lock:
        service = _service_singletons.get(key)
        if service is None:
            service = _service_singletons[key] = build()
        return cast(_ServiceT, service)


def documents(settings: Settings = Depends(get_settings)) -> DocumentService:
    """返回文档服务单例。"""
    return _shared_service("documents", lambda: DocumentService(settings.upload_dir))


def finance_graph(settings: Settings = Depends(get_settings)) -> FinancialGraphService:
    """返回金融知识图谱服务单例（构造包含 Neo4j 镜像等启动逻辑）。"""
    return _shared_service("finance-graph", lambda: FinancialGraphService(settings))


def document_rag(settings: Settings = Depends(get_settings)) -> DocumentRAGService:
    """返回基础 RAG 服务单例，独立于关系图谱问答。"""
    return _shared_service("document-rag", lambda: DocumentRAGService(settings))


def ingestion_workflow(
    graph_service: FinancialGraphService = Depends(finance_graph),
    rag_service: DocumentRAGService = Depends(document_rag),
) -> DocumentIngestionWorkflow:
    """返回 LangGraph 文档入库工作流单例。"""
    return _shared_service("ingestion-workflow", lambda: DocumentIngestionWorkflow(graph_service, rag_service))


def system_rules(settings: Settings = Depends(get_settings)) -> SystemRuleService:
    """返回系统业务规则服务单例。"""
    return _shared_service("system-rules", lambda: SystemRuleService(settings.data_dir))


def knowledge_bases(settings: Settings = Depends(get_settings)) -> KnowledgeBaseService:
    """返回知识库元数据服务单例。"""
    return _shared_service("knowledge-bases", lambda: KnowledgeBaseService(settings.data_dir, settings.upload_dir))


def retrieval_analytics(settings: Settings = Depends(get_settings)) -> RetrievalAnalyticsService:
    """返回真实检索事件统计服务单例。"""
    return _shared_service("retrieval-analytics", lambda: RetrievalAnalyticsService(settings.data_dir))


def custom_sources(settings: Settings = Depends(get_settings)) -> CustomDataSourceService:
    """返回用户自定义数据源服务单例。"""
    return _shared_service("custom-sources", lambda: CustomDataSourceService(settings.data_dir))


@router.get("/knowledge-bases", response_model=list[KnowledgeBase])
def list_knowledge_bases(service: KnowledgeBaseService = Depends(knowledge_bases)) -> list[KnowledgeBase]:
    """返回知识库及实时文档数量。"""
    return service.list()


@router.post("/knowledge-bases", response_model=KnowledgeBase)
def create_knowledge_base(payload: KnowledgeBaseInput, service: KnowledgeBaseService = Depends(knowledge_bases)) -> KnowledgeBase:
    try:
        return service.create(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/knowledge-bases/{knowledge_base_id}", response_model=KnowledgeBase)
def update_knowledge_base(knowledge_base_id: str, payload: KnowledgeBaseInput, service: KnowledgeBaseService = Depends(knowledge_bases)) -> KnowledgeBase:
    try:
        return service.update(knowledge_base_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="知识库不存在。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/knowledge-bases/{knowledge_base_id}", status_code=204)
def delete_knowledge_base(knowledge_base_id: str, service: KnowledgeBaseService = Depends(knowledge_bases)) -> None:
    try:
        service.delete(knowledge_base_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="知识库不存在。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/dashboard", response_model=DashboardSummary)
def dashboard(
    document_service: DocumentService = Depends(documents),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> DashboardSummary:
    """聚合文档、实体、关系和高风险节点数量。"""
    return graph_service.dashboard(len(document_service.list_documents()))


@router.get("/documents", response_model=list[DocumentInfo])
def list_documents(service: DocumentService = Depends(documents)) -> list[DocumentInfo]:
    """返回当前投研文档清单。"""
    return service.list_documents()


@router.get("/documents/{name}/chunks", response_model=list[DocumentChunkInfo])
def document_chunks(
    name: str,
    document_service: DocumentService = Depends(documents),
    rag_service: DocumentRAGService = Depends(document_rag),
) -> list[DocumentChunkInfo]:
    """返回指定文档当前参与 RAG 检索的分块内容。"""
    target = document_service.upload_dir / name
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"文档不存在：{name}")
    metadata = document_service._read_metadata(target)
    return rag_service.document_chunks(str(metadata.get("source_name") or name))


@router.post("/documents/upload", response_model=IngestionResult)
async def upload_document(
    file: UploadFile = File(...),
    knowledge_base_id: str = Form("default"),
    document_service: DocumentService = Depends(documents),
    workflow: DocumentIngestionWorkflow = Depends(ingestion_workflow),
    knowledge_base_service: KnowledgeBaseService = Depends(knowledge_bases),
) -> IngestionResult:
    """保存上传文件，并通过 LangGraph 工作流抽取实体关系、建立向量索引。"""
    try:
        if not knowledge_base_service.exists(knowledge_base_id):
            raise ValueError("所选知识库不存在。")
        document = await document_service.save_upload(file, knowledge_base_id)
        target = document_service.upload_dir / document.name
        return workflow.run(
            target,
            document.source_name or document.name,
            document.knowledge_base_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/documents/{name}/extract", response_model=IngestionResult)
def extract_document(
    name: str,
    document_service: DocumentService = Depends(documents),
    workflow: DocumentIngestionWorkflow = Depends(ingestion_workflow),
) -> IngestionResult:
    """重新解析指定文档，用 LangGraph 工作流替换该文档的旧抽取记录。"""
    target = document_service.upload_dir / name
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"文档不存在：{name}")
    metadata = document_service._read_metadata(target)
    return workflow.run(
        target,
        str(metadata.get("source_name") or name),
        str(metadata.get("knowledge_base_id") or "default"),
    )


@router.delete("/documents/{name}", response_model=DeleteDocumentResponse)
def delete_document(
    name: str,
    document_service: DocumentService = Depends(documents),
    graph_service: FinancialGraphService = Depends(finance_graph),
    rag_service: DocumentRAGService = Depends(document_rag),
) -> DeleteDocumentResponse:
    """同时删除物理文件和该文档贡献的图谱数据。"""
    try:
        metadata = document_service._read_metadata(document_service.upload_dir / name)
        display_name = metadata.get("source_name", name)
        deleted = document_service.delete_document(name)
        graph_service.remove_document(display_name)
        rag_service.remove_document(display_name)
        return DeleteDocumentResponse(deleted=deleted)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/graph", response_model=FinancialGraph)
def graph(
    knowledge_base_id: str | None = None,
    document_name: list[str] | None = Query(default=None),
    service: FinancialGraphService = Depends(finance_graph),
) -> FinancialGraph:
    """返回完整知识图谱，或返回指定知识库来源文档贡献的子图。"""
    return service.graph(knowledge_base_id, document_name)


@router.get("/entities/{entity_id}")
def entity(entity_id: str, service: FinancialGraphService = Depends(finance_graph)):
    """返回指定实体及其一跳邻域。"""
    try:
        selected, neighborhood = service.entity(entity_id)
        return {"entity": selected, "graph": neighborhood}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"实体不存在：{entity_id}") from exc


@router.post("/entities/lookup", response_model=EntityLookupResponse)
def lookup_entity(
    request: EntityLookupRequest,
    service: FinancialGraphService = Depends(finance_graph),
) -> EntityLookupResponse:
    """在已上传文档中查找未入图实体并尝试自动抽取。"""
    return service.lookup_entity_from_documents(request.name)


@router.post("/records/manual", response_model=FinancialQAResponse)
def add_manual_record(
    request: ManualFinancialRecord,
    service: FinancialGraphService = Depends(finance_graph),
) -> FinancialQAResponse:
    """保存一条用户提供、可追溯来源的真实关系。"""
    return service.add_manual_record(request)


@router.post("/analysis/penetration", response_model=PenetrationResponse)
def penetration(
    request: PenetrationRequest,
    service: FinancialGraphService = Depends(finance_graph),
) -> PenetrationResponse:
    """按股权、供应链、担保或关键人物关系执行多跳穿透。"""
    try:
        return service.penetration(request)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"实体不存在：{request.entity_id}") from exc


@router.post("/qa", response_model=FinancialQAResponse)
def qa(
    request: FinancialQARequest,
    service: FinancialGraphService = Depends(finance_graph),
    analytics: RetrievalAnalyticsService = Depends(retrieval_analytics),
) -> FinancialQAResponse:
    """执行基于实体、关系和原文证据的图谱问答，并记录检索指标。"""
    started_at = perf_counter()
    try:
        result = service.answer(request.question)
        analytics.record(
            question=request.question,
            mode="graph",
            backend="知识图谱",
            source_count=len(result.evidence),
            duration_ms=round((perf_counter() - started_at) * 1000),
        )
        return result
    except Exception:
        analytics.record(
            question=request.question,
            mode="graph",
            backend="知识图谱",
            source_count=0,
            duration_ms=round((perf_counter() - started_at) * 1000),
            success=False,
        )
        raise


@router.post("/rag/qa", response_model=DocumentRAGResponse)
def document_qa(
    request: DocumentRAGRequest,
    service: DocumentRAGService = Depends(document_rag),
    analytics: RetrievalAnalyticsService = Depends(retrieval_analytics),
) -> DocumentRAGResponse:
    """执行指定知识库内的文档 RAG，并记录真实检索指标。"""
    started_at = perf_counter()
    try:
        result = service.answer(request.question, request.knowledge_base_id, request.document_names)
        analytics.record(
            question=request.question,
            mode="document",
            backend=result.retrieval_backend,
            source_count=len(result.sources),
            duration_ms=round((perf_counter() - started_at) * 1000),
        )
        return result
    except Exception:
        analytics.record(
            question=request.question,
            mode="document",
            backend="文档检索",
            source_count=0,
            duration_ms=round((perf_counter() - started_at) * 1000),
            success=False,
        )
        raise


@router.post("/rag/qa/stream")
def document_qa_stream(
    request: DocumentRAGRequest,
    service: DocumentRAGService = Depends(document_rag),
) -> StreamingResponse:
    """文档 RAG 流式问答：SSE 先逐 token 推送回答，最终事件携带完整权威结果。

    同步生成器由 Starlette 在线程池中迭代，不阻塞事件循环。
    """
    def event_stream():
        for event in service.answer_stream(request.question, request.knowledge_base_id, request.document_names):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/rag/retrieval-test", response_model=RetrievalPreviewResponse)
def retrieval_test(
    request: DocumentRAGRequest,
    service: DocumentRAGService = Depends(document_rag),
) -> RetrievalPreviewResponse:
    """命中测试：只运行双路召回与 RRF 融合，不调用回答模型，用于调参核对检索质量。"""
    preview = service.retrieval_preview(request.question, request.knowledge_base_id, request.document_names)
    return RetrievalPreviewResponse(backend=preview["backend"], results=preview["results"])


@router.get("/retrieval-analytics", response_model=RetrievalAnalytics)
def get_retrieval_analytics(
    service: RetrievalAnalyticsService = Depends(retrieval_analytics),
) -> RetrievalAnalytics:
    """返回由真实问答请求聚合出的检索运行指标。"""
    return service.summary()


@router.post("/retrieval-analytics/feedback", response_model=AnswerFeedbackStats)
def record_answer_feedback(
    payload: AnswerFeedbackInput,
    service: RetrievalAnalyticsService = Depends(retrieval_analytics),
) -> AnswerFeedbackStats:
    """记录一次回答反馈，并返回聚合后的反馈统计。"""
    service.record_feedback(payload.rating, payload.question, payload.mode)
    return service.feedback_stats()


@router.get("/retrieval-analytics/feedback", response_model=AnswerFeedbackStats)
def get_answer_feedback_stats(
    service: RetrievalAnalyticsService = Depends(retrieval_analytics),
) -> AnswerFeedbackStats:
    """返回回答反馈聚合统计。"""
    return service.feedback_stats()


@router.get("/datasources", response_model=list[DataSourceConfig])
def datasources(
    service: FinancialGraphService = Depends(finance_graph),
    custom_service: CustomDataSourceService = Depends(custom_sources),
) -> list[DataSourceConfig]:
    """返回前端数据源管理页使用的数据源清单，包含用户自定义来源。"""
    configs = service.datasources()
    for source in custom_service.list():
        configs.append(DataSourceConfig(
            id=source.id,
            name=source.name,
            type="REST API" if source.type == "rest" else "RSS / Atom",
            endpoint=source.endpoint,
            enabled=source.enabled,
            schedule=source.sync_schedule,
            status="ready" if source.enabled and source.endpoint else "unconfigured",
        ))
    return configs


@router.get("/datasources/custom", response_model=list[CustomDataSource])
def list_custom_sources(service: CustomDataSourceService = Depends(custom_sources)) -> list[CustomDataSource]:
    """返回用户自定义数据源（密钥脱敏）。"""
    return service.list()


@router.post("/datasources/custom", response_model=CustomDataSource, status_code=201)
def create_custom_source(payload: CustomDataSourceInput, service: CustomDataSourceService = Depends(custom_sources)) -> CustomDataSource:
    """新增一个自定义第三方数据源。"""
    try:
        return service.create(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/datasources/custom/{source_id}", response_model=CustomDataSource)
def update_custom_source(source_id: str, payload: CustomDataSourceInput, service: CustomDataSourceService = Depends(custom_sources)) -> CustomDataSource:
    """更新自定义数据源；api_key 留空表示保留原值。"""
    try:
        return service.update(source_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="数据源不存在。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/datasources/custom/{source_id}", status_code=204)
def delete_custom_source(source_id: str, service: CustomDataSourceService = Depends(custom_sources)) -> None:
    """删除自定义数据源。"""
    try:
        service.delete(source_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="数据源不存在。") from exc


@router.post("/datasources/custom/{source_id}/test", response_model=DataSourceConnectionTestResult)
async def test_custom_source(source_id: str, service: CustomDataSourceService = Depends(custom_sources)) -> DataSourceConnectionTestResult:
    """对自定义数据源发起一次即时连通性测试。"""
    try:
        return await service.test(source_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="数据源不存在。") from exc


@router.get("/datasources/config", response_model=RuntimeDataSourceConfig)
def datasource_config(settings: Settings = Depends(get_settings)) -> RuntimeDataSourceConfig:
    """读取脱敏后的数据源连接配置。"""
    return RuntimeConfigService(settings).read()


@router.put("/datasources/config", response_model=RuntimeDataSourceConfig)
def update_datasource_config(
    payload: RuntimeDataSourceConfigUpdate,
    settings: Settings = Depends(get_settings),
) -> RuntimeDataSourceConfig:
    """持久化数据源配置，空白密钥表示保留原值。"""
    return RuntimeConfigService(settings).update(payload)


@router.post("/datasources/test", response_model=DataSourceConnectionTestResult)
async def test_datasource_connection(
    payload: DataSourceConnectionTestRequest,
    settings: Settings = Depends(get_settings),
) -> DataSourceConnectionTestResult:
    """使用当前表单参数测试一个数据源，不要求先保存。"""
    return await RuntimeConfigService(settings).test_connection(payload)


@router.get("/settings/model", response_model=RuntimeModelConfig)
def model_config(settings: Settings = Depends(get_settings)) -> RuntimeModelConfig:
    """返回本地与第三方模型的脱敏配置和当前选择。"""
    return ModelConfigService(settings).read()


@router.put("/settings/model", response_model=RuntimeModelConfig)
def update_model_config(
    payload: RuntimeModelConfigUpdate,
    settings: Settings = Depends(get_settings),
) -> RuntimeModelConfig:
    """保存对话模型配置；本地向量模型不变，因此无需重建文档索引。"""
    try:
        return ModelConfigService(settings).update(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/settings/model/test", response_model=ModelConnectionTestResult)
async def test_model_connection(
    payload: ModelConnectionTestRequest,
    settings: Settings = Depends(get_settings),
) -> ModelConnectionTestResult:
    """测试本地模型，或从第三方 OpenAI 兼容接口发现可用模型。"""
    return await ModelConfigService(settings).test_connection(payload)


@router.get("/storage/status", response_model=list[StorageStatus])
async def storage_status(service: FinancialGraphService = Depends(finance_graph)) -> list[StorageStatus]:
    """检查本地存储、Neo4j 和 Qdrant 的可用状态。"""
    return await service.storage_status()


@router.get("/settings/rules", response_model=SystemRuleConfiguration)
def get_system_rules(service: SystemRuleService = Depends(system_rules)) -> SystemRuleConfiguration:
    """返回实体别名、关系映射和风险规则。"""
    return service.read()


@router.post("/settings/entity-aliases", response_model=EntityAliasRule)
def create_entity_alias(
    payload: EntityAliasRuleInput,
    rule_service: SystemRuleService = Depends(system_rules),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> EntityAliasRule:
    """新增实体别名，并立即合并现有重复节点。"""
    try:
        result = rule_service.add_alias(payload)
        graph_service.reapply_configured_rules()
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/settings/entity-aliases/{rule_id}", response_model=EntityAliasRule)
def update_entity_alias(
    rule_id: str,
    payload: EntityAliasRuleInput,
    rule_service: SystemRuleService = Depends(system_rules),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> EntityAliasRule:
    """更新实体别名，并立即重新归并图谱节点。"""
    try:
        result = rule_service.update_alias(rule_id, payload)
        graph_service.reapply_configured_rules()
        return result
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="实体别名规则不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/settings/entity-aliases/{rule_id}", status_code=204)
def delete_entity_alias(
    rule_id: str,
    rule_service: SystemRuleService = Depends(system_rules),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> None:
    """删除实体别名规则并重新应用剩余规则。"""
    try:
        rule_service.delete_alias(rule_id)
        graph_service.reapply_configured_rules()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="实体别名规则不存在") from exc


@router.post("/settings/relation-mappings", response_model=RelationMappingRule)
def create_relation_mapping(payload: RelationMappingRuleInput, service: SystemRuleService = Depends(system_rules)) -> RelationMappingRule:
    """新增文档关系短语映射。"""
    try:
        return service.add_relation(payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/settings/relation-mappings/{rule_id}", response_model=RelationMappingRule)
def update_relation_mapping(rule_id: str, payload: RelationMappingRuleInput, service: SystemRuleService = Depends(system_rules)) -> RelationMappingRule:
    """更新文档关系短语映射。"""
    try:
        return service.update_relation(rule_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="关系映射规则不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/settings/relation-mappings/{rule_id}", status_code=204)
def delete_relation_mapping(rule_id: str, service: SystemRuleService = Depends(system_rules)) -> None:
    """删除文档关系短语映射。"""
    try:
        service.delete_relation(rule_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="关系映射规则不存在") from exc


@router.post("/settings/risk-rules", response_model=RiskRule)
def create_risk_rule(
    payload: RiskRuleInput,
    rule_service: SystemRuleService = Depends(system_rules),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> RiskRule:
    """新增风险规则并立即重算节点风险。"""
    try:
        result = rule_service.add_risk(payload)
        graph_service.reapply_configured_rules()
        return result
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/settings/risk-rules/{rule_id}", response_model=RiskRule)
def update_risk_rule(
    rule_id: str,
    payload: RiskRuleInput,
    rule_service: SystemRuleService = Depends(system_rules),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> RiskRule:
    """更新风险规则并立即重算节点风险。"""
    try:
        result = rule_service.update_risk(rule_id, payload)
        graph_service.reapply_configured_rules()
        return result
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="风险规则不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/settings/risk-rules/{rule_id}", status_code=204)
def delete_risk_rule(
    rule_id: str,
    rule_service: SystemRuleService = Depends(system_rules),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> None:
    """删除风险规则并恢复不再命中规则的节点风险。"""
    try:
        rule_service.delete_risk(rule_id)
        graph_service.reapply_configured_rules()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="风险规则不存在") from exc


@router.post("/settings/reload-rules", response_model=SystemOperationResult)
def reload_system_rules(
    document_service: DocumentService = Depends(documents),
    workflow: DocumentIngestionWorkflow = Depends(ingestion_workflow),
    graph_service: FinancialGraphService = Depends(finance_graph),
) -> SystemOperationResult:
    """用最新别名和关系映射经 LangGraph 工作流重抽取全部文档，再应用风险规则。"""
    processed = 0
    for document in document_service.list_documents():
        target = document_service.upload_dir / document.name
        workflow.run(
            target,
            document.source_name or document.name,
            document.knowledge_base_id,
        )
        processed += 1
    nodes, edges = graph_service.reapply_configured_rules()
    return SystemOperationResult(
        success=True,
        message=f"已重新加载规则并处理 {processed} 份文档。",
        nodes_updated=nodes,
        edges_updated=edges,
    )
