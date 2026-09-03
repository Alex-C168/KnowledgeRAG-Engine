"""领域图谱服务：文档入图、可信问答、多跳穿透、证据链和存储状态。"""

import json
import logging
import re
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import httpx
from neo4j import AsyncGraphDatabase

from backend.app.core import llm_client
from backend.app.core.config import Settings
from backend.app.core.http_guard import llm_chat_endpoint
from backend.app.core.prompts import (
    RELATION_EXTRACTION_PROMPT_VERSION,
    RELATION_EXTRACTION_SYSTEM_PROMPT,
    build_relation_extraction_prompt,
)
from backend.app.models.financial import (
    DashboardSummary,
    DataSourceConfig,
    EntityLookupResponse,
    EntityType,
    EvidenceItem,
    FinancialEntity,
    FinancialGraph,
    FinancialQAResponse,
    FinancialRelation,
    ImpactPath,
    IngestionResult,
    ManualFinancialRecord,
    PenetrationRequest,
    PenetrationResponse,
    RelationType,
    StorageStatus,
)
from backend.app.services.graph_algorithms import page_rank, top_influencers
from backend.app.services.neo4j_graph_repository import Neo4jGraphRepository
from backend.app.services.system_rule_service import SystemRuleService

logger = logging.getLogger(__name__)


class FinancialGraphService:
    """围绕金融实体与关系提供完整业务能力，本地 JSON 为权威存储，Neo4j 为镜像与遍历加速。"""

    def __init__(self, settings: Settings) -> None:
        """绑定存储路径、建立可重入锁，并初始化或清理历史演示数据。"""
        self.settings = settings
        self.store_path = settings.data_dir / "financial_graph.json"
        self.sources_path = settings.data_dir / "datasources.json"
        self.rules = SystemRuleService(settings.data_dir)
        self.neo4j = Neo4jGraphRepository(settings)
        self._lock = threading.RLock()
        self._mirror_failure_at = 0.0
        self._ensure_store()
        self._remove_demo_records()
        # 启动时后台镜像当前权威图谱；不可达时仅记录状态，绝不阻塞请求链路。
        threading.Thread(target=self._mirror_to_neo4j, args=(self._read_store(),), daemon=True, name="neo4j-mirror").start()

    def dashboard(self, document_count: int) -> DashboardSummary:
        """计算前端顶部统计指标和图谱最后更新时间。"""
        graph = self.graph()
        modified = datetime.fromtimestamp(self.store_path.stat().st_mtime) if self.store_path.exists() else None
        chunk_count = 0
        rag_index = self.settings.data_dir / "document_rag_index.json"
        if rag_index.exists():
            try:
                chunk_count = len(json.loads(rag_index.read_text(encoding="utf-8")).get("chunks", []))
            except (OSError, ValueError, TypeError):
                chunk_count = 0
        graph_storage = "Neo4j 镜像" if self.neo4j.enabled and self.neo4j.last_sync_ok else "Local JSON"
        return DashboardSummary(
            documents=document_count,
            entities=len(graph.nodes),
            relations=len(graph.edges),
            high_risk_entities=sum(node.risk_level == "high" for node in graph.nodes),
            knowledge_chunks=chunk_count,
            graph_storage=graph_storage,
            vector_storage="Local development mode",
            last_updated_at=modified,
        )

    def graph(
        self,
        knowledge_base_id: str | None = None,
        document_names: list[str] | None = None,
    ) -> FinancialGraph:
        """读取完整图谱，或按关系来源文档过滤为指定知识库子图。"""
        payload = self._read_store()
        graph = FinancialGraph(
            nodes=[FinancialEntity.model_validate(item) for item in payload["nodes"]],
            edges=[FinancialRelation.model_validate(item) for item in payload["edges"]],
        )
        if knowledge_base_id is None and not document_names:
            return graph

        document_knowledge_bases = self._document_knowledge_base_ids(graph.nodes)
        selected_names = {name.casefold() for name in document_names or []}
        document_ids = {
            node.id
            for node in graph.nodes
            if node.type == EntityType.document
            and (knowledge_base_id is None or document_knowledge_bases.get(node.id, "default") == knowledge_base_id)
            and (not selected_names or node.name.casefold() in selected_names)
        }
        selected_edges = [edge for edge in graph.edges if edge.source_doc_id in document_ids]
        selected_node_ids = {
            node_id
            for edge in selected_edges
            for node_id in (edge.source, edge.target)
        } | document_ids
        return FinancialGraph(
            nodes=[node for node in graph.nodes if node.id in selected_node_ids],
            edges=selected_edges,
        )

    def entity(self, entity_id: str) -> tuple[FinancialEntity, FinancialGraph]:
        """查找实体并返回包含所有直接关联边的一跳子图。"""
        graph = self.graph()
        entity = next((node for node in graph.nodes if node.id == entity_id), None)
        if entity is None:
            raise KeyError(entity_id)
        related = [edge for edge in graph.edges if entity_id in {edge.source, edge.target}]
        node_ids = {entity_id}
        for edge in related:
            node_ids.update([edge.source, edge.target])
        return entity, FinancialGraph(
            nodes=[node for node in graph.nodes if node.id in node_ids],
            edges=related,
        )

    def penetration(self, request: PenetrationRequest) -> PenetrationResponse:
        """按关系类型和比例阈值执行限深遍历；Neo4j 可用时用 Cypher 拉取子图加速。"""
        graph = self.graph(request.knowledge_base_id, request.document_names)
        neo4j_subgraph = self._neo4j_penetration_graph(request)
        traversal_backend = "本地 BFS"
        if neo4j_subgraph is not None:
            graph = neo4j_subgraph
            traversal_backend = "Neo4j Cypher"
        node_map = {node.id: node for node in graph.nodes}
        root = node_map.get(request.entity_id)
        if root is None:
            raise KeyError(request.entity_id)

        # 第一步：只构建当前分析策略允许的邻接表，并提前应用比例阈值。
        allowed = self._relation_types_for_analysis(request.analysis_type)
        adjacency: dict[str, list[FinancialRelation]] = {}
        for edge in graph.edges:
            if edge.type not in allowed:
                continue
            if edge.weight is not None and edge.weight < request.threshold:
                continue
            adjacency.setdefault(edge.source, []).append(edge)
            adjacency.setdefault(edge.target, []).append(edge)

        # 第二步：BFS 保存完整实体/关系路径；分数沿每一跳按比例或置信度连乘。
        queue = deque([(root.id, [root.id], [], 1.0)])
        visited_depth = {root.id: 0}
        paths: list[ImpactPath] = []
        selected_edges: dict[str, FinancialRelation] = {}
        selected_nodes = {root.id}

        while queue:
            current, entity_path, relation_path, score = queue.popleft()
            depth = len(relation_path)
            if depth >= request.depth:
                continue
            for edge in adjacency.get(current, []):
                neighbor = edge.target if edge.source == current else edge.source
                if neighbor in entity_path:
                    continue
                edge_score = (edge.weight / 100) if edge.weight is not None else edge.confidence
                impact_score = round(score * max(edge_score, 0.1), 4)
                next_entities = [*entity_path, neighbor]
                next_relations = [*relation_path, edge.id]
                selected_nodes.add(neighbor)
                selected_edges[edge.id] = edge
                description = " → ".join(node_map[item].name for item in next_entities if item in node_map)
                paths.append(
                    ImpactPath(
                        entity_ids=next_entities,
                        relation_ids=next_relations,
                        impact_score=impact_score,
                        description=description,
                    )
                )
                next_depth = depth + 1
                if visited_depth.get(neighbor, request.depth + 1) > next_depth:
                    visited_depth[neighbor] = next_depth
                    queue.append((neighbor, next_entities, next_relations, impact_score))

        # 第三步：把遍历命中的节点和边裁剪为前端可直接展示的可信子图。
        subgraph = FinancialGraph(
            nodes=[node for node in graph.nodes if node.id in selected_nodes],
            edges=list(selected_edges.values()),
        )
        evidence = self._evidence_for_edges(subgraph.edges)
        high_risk = sum(node.risk_level == "high" for node in subgraph.nodes)
        simulation = "；已按节点失效场景计算传导范围" if request.shock_simulation else ""

        # 第四步：加权 PageRank 定位影响传导的关键枢纽（纯 Python，确定性）。
        entity_ids = [node.id for node in subgraph.nodes if node.type != EntityType.document]
        weighted_edges = [
            (edge.source, edge.target, edge.weight if edge.weight is not None else edge.confidence)
            for edge in subgraph.edges
        ]
        ranks = page_rank(entity_ids, weighted_edges)
        leaders = top_influencers(ranks, limit=1)
        leader_note = ""
        if leaders and leaders[0][1] > 0:
            leader = node_map.get(leaders[0][0])
            if leader:
                leader_note = f" 关键枢纽为 {leader.name}（PageRank {leaders[0][1]:.4f}）。"
        summary = (
            f"以 {root.name} 为起点，在 {request.depth} 层内识别到 {len(subgraph.nodes) - 1} 个关联实体、"
            f"{len(subgraph.edges)} 条关系和 {high_risk} 个高风险节点{simulation}。"
            f"{leader_note} 图遍历后端：{traversal_backend}。"
        )
        metrics = {
            "affected_entities": max(0, len(subgraph.nodes) - 1),
            "relation_count": len(subgraph.edges),
            "high_risk_entities": high_risk,
            "max_depth": request.depth,
            "traversal_backend": traversal_backend,
        }
        if leaders and leaders[0][1] > 0:
            leader = node_map.get(leaders[0][0])
            if leader:
                metrics["pagerank_leader"] = leader.name
        return PenetrationResponse(
            root=root,
            graph=subgraph,
            paths=sorted(paths, key=lambda item: item.impact_score, reverse=True),
            metrics=metrics,
            summary=summary,
            evidence=evidence,
        )

    def _neo4j_penetration_graph(self, request: PenetrationRequest) -> FinancialGraph | None:
        """Neo4j 可用且未限定文档范围时，用 Cypher 变长路径拉取限深子图。"""
        if not self.neo4j.enabled or request.knowledge_base_id is not None or request.document_names:
            return None
        try:
            nodes_raw, edges_raw = self.neo4j.fetch_subgraph(
                request.entity_id,
                request.depth,
                [relation.value for relation in self._relation_types_for_analysis(request.analysis_type)],
            )
        except Exception:
            return None
        if not any(node.get("id") == request.entity_id for node in nodes_raw):
            return None
        nodes: list[FinancialEntity] = []
        for item in nodes_raw:
            try:
                nodes.append(FinancialEntity.model_validate(item))
            except Exception:
                continue
        edges: list[FinancialRelation] = []
        for item in edges_raw:
            if not item.get("id"):
                continue
            try:
                relation = FinancialRelation.model_validate(item)
            except Exception:
                continue
            if relation.weight is not None and relation.weight < request.threshold:
                continue
            edges.append(relation)
        return FinancialGraph(nodes=nodes, edges=edges)

    def answer(self, question: str) -> FinancialQAResponse:
        """链接问题中的实体，选择关系策略，并以穿透结果生成不编造的回答。"""
        graph = self.graph()
        normalized = question.lower().replace(" ", "")

        # “名称中带常州”属于图谱属性筛选，不应被误判成一个完整企业名称。
        name_keyword = self._company_name_filter_keyword(question)
        if name_keyword:
            return self._answer_company_name_filter(graph, name_keyword)

        matched_nodes = []
        for node in graph.nodes:
            candidates = [node.name, *self.rules.aliases_for(node.name)]
            if any(
                candidate.lower().replace(" ", "") in normalized
                or self._entity_alias(candidate) in normalized
                for candidate in candidates
            ):
                matched_nodes.append(node)
        if not matched_nodes:
            unresolved = self._guess_entity_name(question)
            return FinancialQAResponse(
                answer=(
                    f"当前图谱中还没有“{unresolved}”的可信数据。系统不会编造该企业的供应商或关系。"
                    "你可以先从已上传文档自动查找，或在页面录入带来源和原文证据的关系。"
                ),
                graph=FinancialGraph(),
                evidence=[],
                trace=["实体链接：未命中", "外部数据：尚未配置企业数据 API", "安全回答：未生成假设关系"],
                unresolved_entity=unresolved,
            )

        root = matched_nodes[0]
        analysis_type = "entity_relationship"
        if any(term in normalized for term in ["供应", "采购", "客户", "上下游"]):
            analysis_type = "supply_chain"
        elif any(term in normalized for term in ["股权", "持股", "控股", "股东"]):
            analysis_type = "equity"
        if any(term in normalized for term in ["担保", "关联交易"]):
            analysis_type = "guarantee"
        response = self.penetration(
            PenetrationRequest(entity_id=root.id, analysis_type=analysis_type, depth=3, threshold=0)
        )
        relations = []
        node_map = {node.id: node for node in response.graph.nodes}
        for edge in response.graph.edges:
            source = node_map.get(edge.source)
            target = node_map.get(edge.target)
            if source and target:
                weight = f"（{edge.weight:g}%）" if edge.weight is not None else ""
                relations.append(f"- {source.name} {edge.label} {target.name}{weight}")
        answer = response.summary
        if relations:
            answer += "\n\n关键关系：\n" + "\n".join(relations[:12])
        else:
            answer = f"已找到实体“{root.name}”，但当前图谱中还没有带证据的关联关系。"
        evidence = response.evidence or self._entity_evidence(root)
        return FinancialQAResponse(
            answer=answer,
            graph=response.graph,
            evidence=evidence,
            trace=[
                f"实体链接：{root.name}",
                f"检索策略：{analysis_type}",
                "图遍历：最多 3 层",
                "证据校验：仅返回带来源的关系",
            ],
        )

    def _answer_company_name_filter(self, graph: FinancialGraph, keyword: str) -> FinancialQAResponse:
        """确定性筛选公司名称，并返回匹配实体、相关业务边和来源证据。"""
        normalized_keyword = keyword.lower().replace(" ", "")
        matched = [
            node
            for node in graph.nodes
            if node.type == EntityType.company
            and normalized_keyword in node.name.lower().replace(" ", "")
        ]
        matched.sort(key=lambda node: node.name)
        if not matched:
            return FinancialQAResponse(
                answer=f"当前图谱中没有公司名称包含“{keyword}”的企业。",
                graph=FinancialGraph(),
                evidence=[],
                trace=[f"名称筛选：{keyword}", "匹配企业：0", "数据范围：当前已入图公司实体"],
            )

        matched_ids = {node.id for node in matched}
        # 名称列表查询只返回命中实体，避免把股东、人员等邻居误当成筛选结果。
        result_graph = FinancialGraph(nodes=matched, edges=[])

        mention_edges = [
            edge
            for edge in graph.edges
            if edge.type == RelationType.mentions and edge.target in matched_ids
        ]
        sourced_business_edges = [
            edge
            for edge in graph.edges
            if edge.type != RelationType.mentions
            and (edge.source in matched_ids or edge.target in matched_ids)
            and edge.evidence
        ]
        evidence = self._evidence_for_edges([*mention_edges, *sourced_business_edges])
        deduplicated_evidence: list[EvidenceItem] = []
        evidence_keys: set[tuple[str, str, str | None]] = set()
        for item in evidence:
            key = (item.document_id, item.excerpt, item.relation_id)
            if key not in evidence_keys:
                evidence_keys.add(key)
                deduplicated_evidence.append(item)

        company_list = "\n".join(f"{index}. {node.name}" for index, node in enumerate(matched, start=1))
        return FinancialQAResponse(
            answer=f"当前图谱中共有 {len(matched)} 家公司名称包含“{keyword}”：\n\n{company_list}",
            graph=result_graph,
            evidence=deduplicated_evidence[:20],
            trace=[
                f"名称筛选：{keyword}",
                f"匹配企业：{len(matched)}",
                "数据范围：当前已入图公司实体",
            ],
        )

    def lookup_entity_from_documents(self, name: str) -> EntityLookupResponse:
        """扫描已上传 Markdown；命中名称时重新入图并返回实体邻域。"""
        normalized = name.strip()
        graph = self.graph()
        existing = next((node for node in graph.nodes if node.name.lower() == normalized.lower()), None)
        if existing:
            _, neighborhood = self.entity(existing.id)
            return EntityLookupResponse(status="found", message="实体已存在于当前图谱。", entity=existing, graph=neighborhood)

        candidates = sorted(self.settings.upload_dir.glob("*.md")) if self.settings.upload_dir.exists() else []
        matched = []
        ingestion = None
        for document in candidates:
            text = document.read_text(encoding="utf-8", errors="replace")
            if normalized not in text:
                continue
            matched.append(document)
            metadata_path = document.with_name(f"{document.stem}.metadata.json")
            display_name = document.name
            if metadata_path.exists():
                try:
                    display_name = json.loads(metadata_path.read_text(encoding="utf-8")).get("source_name", document.name)
                except Exception:
                    pass
            ingestion = self.ingest_document(document, display_name)

        if not matched:
            return EntityLookupResponse(
                status="not_found",
                message=(
                    f"已扫描 {len(candidates)} 份上传文档，没有找到“{normalized}”。"
                    "请上传包含该企业的公告、财报或研报，或者配置企业数据 API。"
                ),
            )

        graph = self.graph()
        entity = next((node for node in graph.nodes if node.name.lower() == normalized.lower()), None)
        if entity is None:
            return EntityLookupResponse(
                status="evidence_only",
                message=f"在 {len(matched)} 份文档中找到该名称，但自动抽取未确认它是企业。请人工录入并保留证据。",
                ingestion=ingestion,
            )
        _, neighborhood = self.entity(entity.id)
        return EntityLookupResponse(
            status="imported",
            message=f"已从 {len(matched)} 份文档抽取并入图。",
            entity=entity,
            graph=neighborhood,
            ingestion=ingestion,
        )

    def add_manual_record(self, record: ManualFinancialRecord) -> FinancialQAResponse:
        """把用户提供的实体和带来源关系写入图谱，然后复用问答流程返回结果。"""
        payload = self._read_store()
        nodes = {item["id"]: item for item in payload["nodes"]}
        edges = {item["id"]: item for item in payload["edges"]}
        document_id = self._stable_id("document", record.source_title)
        nodes[document_id] = FinancialEntity(
            id=document_id,
            name=record.source_title,
            type=EntityType.document,
            properties={"source_url": record.source_url, "manual": True},
        ).model_dump(mode="json")

        entity_name = self.rules.resolve_entity_name(record.entity_name)
        entity_id = self._stable_id("company", entity_name)
        nodes[entity_id] = FinancialEntity(
            id=entity_id,
            name=entity_name,
            type=EntityType.company,
            code=record.entity_code,
            properties={
                "origin": "manual-entry",
                "source_title": record.source_title,
                "source_url": record.source_url,
                "evidence": record.evidence,
            },
        ).model_dump(mode="json")

        if record.counterparty_name:
            counterparty_name = self.rules.resolve_entity_name(record.counterparty_name)
            counterparty_id = self._stable_id("company", counterparty_name)
            if counterparty_id not in nodes:
                nodes[counterparty_id] = FinancialEntity(
                    id=counterparty_id,
                    name=counterparty_name,
                    type=EntityType.company,
                    properties={"origin": "manual-entry"},
                ).model_dump(mode="json")
            source_id, target_id = (
                (counterparty_id, entity_id)
                if record.relation_direction == "incoming"
                else (entity_id, counterparty_id)
            )
            relation_id = self._stable_id(
                record.relation_type.value,
                f"{source_id}:{target_id}:{document_id}",
            )
            edges[relation_id] = FinancialRelation(
                id=relation_id,
                source=source_id,
                target=target_id,
                type=record.relation_type,
                label=record.relation_label or self._relation_label(record.relation_type),
                weight=record.weight,
                confidence=1,
                source_doc_id=document_id,
                evidence=record.evidence,
            ).model_dump(mode="json")

        updated = self._apply_configured_rules({"nodes": list(nodes.values()), "edges": list(edges.values())})
        self._write_store(updated)
        return self.answer(entity_name)

    def ingest_document(
        self,
        document_path: Path,
        display_name: str | None = None,
        knowledge_base_id: str | None = None,
    ) -> IngestionResult:
        """从文档抽取规范企业名、提及边和显式业务关系，并保存原文证据。"""
        text = document_path.read_text(encoding="utf-8", errors="replace")
        document_name = display_name or document_path.name
        resolved_knowledge_base_id = knowledge_base_id or self._knowledge_base_id_for_document(document_path)
        payload = self._read_store()
        nodes = {item["id"]: item for item in payload["nodes"]}
        edges = {item["id"]: item for item in payload["edges"]}
        document_id = self._stable_id("document", document_name)
        if document_id in nodes:
            # 同名文档重抽取必须先移除旧结果，避免简称、旧关系和历史证据残留。
            self.remove_document(document_name)
            payload = self._read_store()
            nodes = {item["id"]: item for item in payload["nodes"]}
            edges = {item["id"]: item for item in payload["edges"]}
        nodes[document_id] = FinancialEntity(
            id=document_id,
            name=document_name,
            type=EntityType.document,
            properties={
                "path": str(document_path),
                "ingested_at": datetime.now().isoformat(),
                "knowledge_base_id": resolved_knowledge_base_id,
            },
        ).model_dump(mode="json")

        # 先建立文档节点和企业提及边，保证每个实体都能回溯到来源文件。
        company_names = self._extract_company_names(text)
        canonical_company_names = self._extract_canonical_company_names(text)
        person_names = self._extract_person_names(text)
        risk_annotations = self._extract_risk_annotations(text, canonical_company_names)
        created_entities = 0
        created_relations = 0
        for name in company_names:
            entity_id = self._stable_id("company", name)
            if entity_id not in nodes:
                risk = risk_annotations.get(name, {})
                nodes[entity_id] = FinancialEntity(
                    id=entity_id,
                    name=name,
                    type=EntityType.person if name in person_names else EntityType.company,
                    risk_level=str(risk.get("risk_level", "normal")),
                    tags=list(risk.get("tags", [])),
                    properties={
                        "origin": "document-extraction",
                        "base_risk_level": str(risk.get("risk_level", "normal")),
                        **dict(risk.get("properties", {})),
                    },
                ).model_dump(mode="json")
                created_entities += 1
            relation_id = self._stable_id("mentions", f"{document_id}:{entity_id}")
            if relation_id not in edges:
                excerpt = self._evidence_excerpt(text, name)
                edges[relation_id] = FinancialRelation(
                    id=relation_id,
                    source=document_id,
                    target=entity_id,
                    type=RelationType.mentions,
                    label="提及",
                    confidence=0.95,
                    source_doc_id=document_id,
                    evidence=excerpt,
                ).model_dump(mode="json")
                created_relations += 1

        # 再解析股权、供应、客户、担保、任职等业务边，并统一简称到规范全称。
        extracted = list(self._extract_explicit_relations(text))
        if self.settings.llm_extraction_enabled:
            # LLM 抽取补充正则难覆盖的长距依赖与复杂句式；正则+词典结果仍保留为校验层。
            extracted.extend(self._llm_extract_relations(text, canonical_company_names))
        for source_name, relation_type, target_name, weight, evidence in extracted:
            created_entities_delta, created_relations_delta = self._register_extracted_relation(
                nodes,
                edges,
                document_id,
                source_name,
                relation_type,
                target_name,
                weight,
                evidence,
                canonical_company_names,
                person_names,
                risk_annotations,
            )
            created_entities += created_entities_delta
            created_relations += created_relations_delta

        updated = self._apply_configured_rules({"nodes": list(nodes.values()), "edges": list(edges.values())})
        self._write_store(updated)
        return IngestionResult(
            document_name=document_name,
            entities_created=created_entities,
            relations_created=created_relations,
            status="completed",
        )

    def _register_extracted_relation(
        self,
        nodes: dict[str, dict],
        edges: dict[str, dict],
        document_id: str,
        raw_source: str,
        relation_type: RelationType,
        raw_target: str,
        weight: float | None,
        evidence: str,
        canonical_names: list[str],
        person_names: set[str],
        risk_annotations: dict[str, dict],
    ) -> tuple[int, int]:
        """登记一条抽取关系并按需创建端点实体；返回 (新增实体数, 新增关系数)。"""
        source_name = self._resolve_entity_name(raw_source, canonical_names)
        target_name = self._resolve_entity_name(raw_target, canonical_names)
        source_id = self._stable_id("company", source_name)
        target_id = self._stable_id("company", target_name)
        created_entities = 0
        for entity_id, name in [(source_id, source_name), (target_id, target_name)]:
            if entity_id not in nodes:
                risk = risk_annotations.get(name, {})
                nodes[entity_id] = FinancialEntity(
                    id=entity_id,
                    name=name,
                    type=EntityType.person if name in person_names else EntityType.company,
                    risk_level=str(risk.get("risk_level", "normal")),
                    tags=list(risk.get("tags", [])),
                    properties={
                        "origin": "document-extraction",
                        "base_risk_level": str(risk.get("risk_level", "normal")),
                        **dict(risk.get("properties", {})),
                    },
                ).model_dump(mode="json")
                created_entities += 1
        if source_id == target_id:
            return created_entities, 0
        created_relations = 0
        relation_id = self._stable_id(relation_type.value, f"{source_id}:{target_id}:{document_id}")
        if relation_id not in edges:
            edges[relation_id] = FinancialRelation(
                id=relation_id,
                source=source_id,
                target=target_id,
                type=relation_type,
                label=self._relation_label(relation_type, evidence),
                weight=weight,
                confidence=0.9,
                source_doc_id=document_id,
                evidence=evidence,
            ).model_dump(mode="json")
            created_relations = 1
        return created_entities, created_relations

    _LLM_RELATION_TYPES = {
        "HOLDS_SHARE": RelationType.holds_share,
        "SUPPLIES_TO": RelationType.supplies_to,
        "CUSTOMER_OF": RelationType.customer_of,
        "GUARANTEE_FOR": RelationType.guarantee_for,
        "EMPLOYED_BY": RelationType.employed_by,
        "OWNS": RelationType.owns,
    }

    def _llm_extract_relations(
        self,
        text: str,
        canonical_names: list[str],
    ) -> list[tuple[str, RelationType, str, float | None, str]]:
        """LLM 结构化抽取：输出经校验层纠偏（名称必须在原文中出现）后才参与入图。"""
        if not self.settings.llm_api_base or len(text) < 50:
            return []
        known = "、".join(canonical_names[:40]) or "（请从原文中识别企业全称）"
        prompt = build_relation_extraction_prompt(text[:6000], known)
        try:
            endpoint = llm_chat_endpoint(self.settings.llm_api_base, self.settings.llm_allow_private_endpoints)
        except ValueError as exc:
            logger.error("关系抽取 LLM 地址不合法：%s", exc)
            return []
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"

        def request_payload(use_json_mode: bool) -> dict:
            body = {
                "model": self.settings.chat_model,
                "messages": [
                    {"role": "system", "content": RELATION_EXTRACTION_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
                "max_tokens": 1500,
            }
            if use_json_mode:
                body["response_format"] = {"type": "json_object"}
            return body

        content: str | None = None
        for use_json_mode in (True, False):
            try:
                # 传输细节（重试退避、熔断、用量日志）统一由 llm_client 承担。
                response = llm_client.post_json(
                    url=endpoint,
                    headers=headers,
                    payload=request_payload(use_json_mode),
                    timeout=60,
                    retry_delays=llm_client.parse_retry_delays(self.settings.llm_retry_delays),
                    allow_private=self.settings.llm_allow_private_endpoints,
                    breaker_threshold=self.settings.llm_breaker_threshold,
                    breaker_cooldown=self.settings.llm_breaker_cooldown_seconds,
                    label="关系抽取",
                    model=self.settings.chat_model,
                    prompt_version=RELATION_EXTRACTION_PROMPT_VERSION,
                )
            except llm_client.LLMError as exc:
                if use_json_mode and exc.status_code == 400:
                    # 部分 OpenAI 兼容网关不支持 response_format，退回普通模式重试一次。
                    logger.info("关系抽取 JSON 模式被拒绝 status=400，改用普通模式重试")
                    continue
                if exc.status_code in (401, 403):
                    logger.error("关系抽取鉴权失败，请检查 llm_api_key 配置")
                else:
                    logger.warning("关系抽取跳过本次抽取 error_type=%s", exc.error_type)
                return []
            content = response.json()["choices"][0]["message"]["content"].strip()
            break
        if content is None:
            return []
        rows = self._parse_relation_rows(content)
        logger.info(
            "关系抽取完成 model=%s prompt_version=%s raw_rows=%d",
            self.settings.chat_model, RELATION_EXTRACTION_PROMPT_VERSION, len(rows),
        )

        validated: list[tuple[str, RelationType, str, float | None, str]] = []
        for row in rows[:40]:
            if not isinstance(row, dict):
                continue
            source = str(row.get("source") or "").strip("，。；：:、*` ")
            target = str(row.get("target") or "").strip("，。；：:、*` ")
            relation_type = self._LLM_RELATION_TYPES.get(str(row.get("relation_type") or "").strip().upper())
            evidence = str(row.get("evidence") or "").strip()
            # 校验层：实体名称必须能在原文中找到依据，阻断模型幻觉实体。
            if not relation_type or len(source) < 2 or len(target) < 2 or source == target:
                continue
            if source not in text or target not in text:
                continue
            weight = row.get("weight")
            weight_value = float(weight) if isinstance(weight, (int, float)) and 0 <= float(weight) <= 100 else None
            validated.append((
                source,
                relation_type,
                target,
                weight_value,
                evidence[:300] or f"{source} {relation_type.value} {target}",
            ))
        logger.info("关系抽取校验层保留 %d/%d 条关系", len(validated), len(rows[:40]))
        return validated

    @staticmethod
    def _parse_relation_rows(content: str) -> list:
        """解析模型返回的关系列表；兼容 {"relations": [...]}、裸数组与代码围栏包裹形态。"""
        candidate = content.strip()
        fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", candidate, re.S)
        if fenced:
            candidate = fenced.group(1).strip()
        data: object = None
        try:
            data = json.loads(candidate)
        except (ValueError, TypeError):
            match = re.search(r"\{.*\}|\[.*\]", candidate, re.S)
            if match:
                try:
                    data = json.loads(match.group(0))
                except (ValueError, TypeError):
                    return []
        if isinstance(data, dict):
            data = data.get("relations", [])
        return data if isinstance(data, list) else []

    def reapply_configured_rules(self) -> tuple[int, int]:
        """把最新别名和风险规则应用到现有图谱并原子保存。"""
        payload = self._apply_configured_rules(self._read_store())
        self._write_store(payload)
        return len(payload["nodes"]), len(payload["edges"])

    def remove_document(self, document_name: str) -> None:
        """删除文档节点、该文档贡献的边，以及不再被任何边引用的抽取实体。"""
        document_id = self._stable_id("document", document_name)
        payload = self._read_store()
        payload["nodes"] = [node for node in payload["nodes"] if node["id"] != document_id]
        payload["edges"] = [
            edge
            for edge in payload["edges"]
            if edge["source_doc_id"] != document_id and document_id not in {edge["source"], edge["target"]}
        ]
        referenced_ids = {
            entity_id
            for edge in payload["edges"]
            for entity_id in [edge["source"], edge["target"], edge["source_doc_id"]]
        }
        payload["nodes"] = [
            node
            for node in payload["nodes"]
            if node.get("properties", {}).get("origin") != "document-extraction"
            or node["id"] in referenced_ids
        ]
        self._write_store(payload)

    def datasources(self) -> list[DataSourceConfig]:
        """合并默认数据源与持久化清单，供前端分组展示。"""
        defaults = [
            DataSourceConfig(id="local", name="本地投研文档", type="directory", endpoint=str(self.settings.upload_dir), enabled=True, status="ready"),
            DataSourceConfig(
                id="company-data-api",
                name="企业工商/关系数据 API",
                type="rest",
                endpoint=self.settings.company_data_api_base or "待用户提供 Base URL 与 API Key",
                enabled=bool(self.settings.company_data_api_base and self.settings.company_data_api_key),
                status="ready" if self.settings.company_data_api_base and self.settings.company_data_api_key else "unconfigured",
            ),
            DataSourceConfig(
                id="announcement-api",
                name="公告 REST API",
                type="rest",
                endpoint=self.settings.announcement_api_base or "待用户提供 Base URL 与 API Key",
                enabled=bool(self.settings.announcement_api_base and self.settings.announcement_api_key),
                schedule=self.settings.announcement_sync_schedule or None,
                status="ready" if self.settings.announcement_api_base and self.settings.announcement_api_key else "unconfigured",
            ),
            DataSourceConfig(
                id="finance-rss",
                name="财经新闻 RSS",
                type="rss",
                endpoint=self.settings.finance_rss_url or "待用户提供 RSS/Atom 地址",
                enabled=bool(self.settings.finance_rss_url),
                schedule=self.settings.finance_rss_sync_schedule or None,
                status="ready" if self.settings.finance_rss_url else "unconfigured",
            ),
        ]
        existing: dict[str, DataSourceConfig] = {}
        if self.sources_path.exists():
            try:
                existing = {
                    item.id: item
                    for item in [DataSourceConfig.model_validate(value) for value in json.loads(self.sources_path.read_text(encoding="utf-8"))]
                }
            except Exception:
                existing = {}
        managed_ids = {"local", "company-data-api", "announcement-api", "finance-rss"}
        merged = [existing.get(item.id, item) if item.id not in managed_ids else item for item in defaults]
        self.sources_path.write_text(
            json.dumps([item.model_dump(mode="json") for item in merged], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return merged

    async def storage_status(self) -> list[StorageStatus]:
        """实际探测 Neo4j/Qdrant，并说明不可用时采用的本地降级存储。"""
        neo4j_configured = bool(self.settings.neo4j_uri and self.settings.neo4j_user and self.settings.neo4j_password)
        neo4j_available = False
        neo4j_detail = "未配置完整凭据，当前使用本地 JSON 图存储。"
        if neo4j_configured:
            try:
                driver = AsyncGraphDatabase.driver(
                    self.settings.neo4j_uri,
                    auth=(self.settings.neo4j_user, self.settings.neo4j_password),
                    connection_timeout=6,
                )
                try:
                    await driver.verify_connectivity()
                    neo4j_available = True
                    neo4j_detail = "连接和身份验证正常。"
                finally:
                    await driver.close()
            except Exception as exc:
                detail = str(exc).strip()
                neo4j_detail = f"连接检测失败：{detail[:200]}" if detail else "连接检测失败。"
        results = [StorageStatus(
            service="Neo4j",
            configured=neo4j_configured,
            available=neo4j_available,
            endpoint=self.settings.neo4j_uri,
            detail=neo4j_detail,
        )]
        qdrant_configured = bool(self.settings.qdrant_url)
        qdrant_available = False
        detail = "未连接，当前使用本地开发检索。"
        if qdrant_configured:
            try:
                async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
                    headers = {"api-key": self.settings.qdrant_api_key} if self.settings.qdrant_api_key else {}
                    response = await client.get(f"{self.settings.qdrant_url.rstrip('/')}/collections", headers=headers)
                    qdrant_available = response.is_success
                    detail = "连接正常。" if qdrant_available else f"HTTP {response.status_code}"
            except Exception:
                pass
        results.append(
            StorageStatus(
                service="Qdrant",
                configured=qdrant_configured,
                available=qdrant_available,
                endpoint=self.settings.qdrant_url,
                detail=detail,
            )
        )
        return results

    def _ensure_store(self) -> None:
        """保证数据目录和最小空图 JSON 文件存在。"""
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        if self.store_path.exists():
            return
        self._write_store({"nodes": [], "edges": []})

    def _remove_demo_records(self) -> None:
        """一次性清除旧版本硬编码演示节点，防止测试数据混入用户图谱。"""
        payload = self._read_store()
        demo_ids = {
            node["id"]
            for node in payload["nodes"]
            if node.get("properties", {}).get("demo") is True
        }
        if not demo_ids:
            return
        payload["nodes"] = [node for node in payload["nodes"] if node["id"] not in demo_ids]
        payload["edges"] = [
            edge
            for edge in payload["edges"]
            if edge.get("source_doc_id") not in demo_ids
            and edge.get("source") not in demo_ids
            and edge.get("target") not in demo_ids
        ]
        self._write_store(payload)

    def _read_store(self) -> dict[str, list[dict]]:
        """在锁保护下读取完整 JSON 图存储。"""
        with self._lock:
            return json.loads(self.store_path.read_text(encoding="utf-8"))

    def _write_store(self, payload: dict[str, list[dict]]) -> None:
        """通过临时文件原子替换图存储，随后把最新图谱镜像到 Neo4j。"""
        with self._lock:
            temporary = self.store_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(self.store_path)
        self._mirror_to_neo4j(payload)

    _mirror_cooldown_seconds = 300.0

    def _mirror_to_neo4j(self, payload: dict[str, list[dict]]) -> None:
        """Neo4j 凭据齐全时全量镜像最新图谱；失败只记录状态并进入冷却期，不影响本地权威存储。"""
        if not self.neo4j.enabled:
            return
        if time.monotonic() - self._mirror_failure_at < self._mirror_cooldown_seconds:
            return
        try:
            self.neo4j.sync_graph(payload["nodes"], payload["edges"])
            self._mirror_failure_at = 0.0
        except Exception as exc:
            # 对不可达主机（如 DNS 失败）的单次尝试可能耗时数十秒，冷却期内跳过镜像以免拖慢写入链路。
            self._mirror_failure_at = time.monotonic()
            self.neo4j.last_sync_ok = False
            detail = str(exc).strip()
            self.neo4j.last_sync_error = detail[:200] if detail else "未知错误"

    def _relation_types_for_analysis(self, analysis_type: str) -> set[RelationType]:
        """把前端分析策略映射为遍历允许的底层关系类型集合。"""
        business_types = set(RelationType) - {RelationType.mentions}
        mapping = {
            "entity_relationship": business_types,
            "document_association": {RelationType.mentions},
            "knowledge_path": business_types,
            "citation": {RelationType.mentions},
            "similarity": set(),
            "equity": {RelationType.holds_share, RelationType.owns},
            "supply_chain": {RelationType.supplies_to, RelationType.customer_of},
            "guarantee": {RelationType.guarantee_for},
            "person": {RelationType.employed_by, RelationType.holds_share},
            "industry": {RelationType.supplies_to, RelationType.customer_of, RelationType.competes_with},
        }
        return mapping.get(analysis_type, business_types)

    def _evidence_for_edges(self, edges: list[FinancialRelation]) -> list[EvidenceItem]:
        """把关系边转换成包含来源文件名和原文片段的证据链。"""
        graph = self.graph()
        documents = {node.id: node for node in graph.nodes if node.type == EntityType.document}
        result = []
        for edge in edges:
            document = documents.get(edge.source_doc_id)
            result.append(
                EvidenceItem(
                    document_id=edge.source_doc_id,
                    title=document.name if document else edge.source_doc_id,
                    path=str(document.properties.get("path")) if document and document.properties.get("path") else None,
                    excerpt=edge.evidence,
                    relation_id=edge.id,
                )
            )
        return result

    def _knowledge_base_id_for_document(self, document_path: Path) -> str:
        """Read the knowledge-base ownership stored beside a normalized document."""
        metadata_path = document_path.with_name(f"{document_path.stem}.metadata.json")
        if not metadata_path.exists():
            return "default"
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return "default"
        return str(metadata.get("knowledge_base_id") or "default")

    def _document_knowledge_base_ids(self, nodes: list[FinancialEntity]) -> dict[str, str]:
        """Resolve document ownership for both newly tagged and existing graph records."""
        result = {
            node.id: str(node.properties.get("knowledge_base_id"))
            for node in nodes
            if node.type == EntityType.document and node.properties.get("knowledge_base_id")
        }
        if not self.settings.upload_dir.exists():
            return result
        for metadata_path in self.settings.upload_dir.glob("*.metadata.json"):
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            source_name = str(metadata.get("source_name") or f"{metadata_path.stem.removesuffix('.metadata')}.md")
            result[self._stable_id("document", source_name)] = str(metadata.get("knowledge_base_id") or "default")
        return result

    def _entity_evidence(self, entity: FinancialEntity) -> list[EvidenceItem]:
        """读取手工实体或外部数据实体自身携带的证据。"""
        evidence = entity.properties.get("evidence")
        source_title = entity.properties.get("source_title")
        if not isinstance(evidence, str) or not evidence:
            return []
        return [
            EvidenceItem(
                document_id=self._stable_id("document", str(source_title or entity.name)),
                title=str(source_title or "人工录入来源"),
                path=str(entity.properties.get("source_url")) if entity.properties.get("source_url") else None,
                excerpt=evidence,
            )
        ]

    def _guess_entity_name(self, question: str) -> str:
        """从未命中问题中提取用户可能正在查询的实体名称。"""
        cleaned = re.sub(r"[？?。！!，,]", "", question).strip()
        cleaned = re.sub(r"^(请问|请查询|查询一下|帮我查询|帮我分析)", "", cleaned)
        if "的" in cleaned:
            candidate = cleaned.split("的", 1)[0]
        else:
            candidate = re.split(r"(?:核心供应商|供应商|实际控制人|股东|客户|会影响)", cleaned, maxsplit=1)[0]
        return candidate.strip()[:100] or "目标企业"

    def _company_name_filter_keyword(self, question: str) -> str | None:
        """识别“公司名称中带/包含某词”的列表查询并提取筛选关键词。"""
        cleaned = re.sub(r"[？?。！!]", "", question).strip()
        patterns = [
            r"(?:公司|企业)(?:名称|名字|名)?中(?:带有?|包含|含有?|出现)[“\"'‘’]?(.+?)[”\"'‘’]?(?:字样)?(?:的)?(?:有哪(?:些)?|哪些|都有哪些)?(?:公司|企业)?$",
            r"(?:有哪(?:些)?|哪些|都有哪些)(?:公司|企业)(?:名称|名字|名)?中(?:带有?|包含|含有?)[“\"'‘’]?(.+?)[”\"'‘’]?(?:字样)?$",
            r"(?:查找|查询|列出|统计)(?:公司|企业)?(?:名称|名字|名)?中(?:带有?|包含|含有?)[“\"'‘’]?(.+?)[”\"'‘’]?(?:字样)?(?:的)?(?:公司|企业)?$",
        ]
        for pattern in patterns:
            match = re.search(pattern, cleaned, re.I)
            if not match:
                continue
            keyword = match.group(1).strip(" ，,、：:;；“”\"'‘’")
            if 1 <= len(keyword) <= 40:
                return keyword
        return None

    def _entity_alias(self, name: str) -> str:
        """统一括号、空白和公司后缀，生成仅用于消歧匹配的别名。"""
        normalized = name.replace("(", "（").replace(")", "）")
        normalized = re.sub(r"[\s*`\"'“”‘’]", "", normalized.lower())
        previous = None
        while previous != normalized:
            previous = normalized
            normalized = re.sub(
                r"(?:股份有限公司|有限责任公司|集团有限公司|有限公司|集团|公司)$",
                "",
                normalized,
            )
        return normalized

    def _extract_canonical_company_names(self, text: str) -> list[str]:
        """从标题、简称声明、加粗文本和表格中收集企业规范全称。"""
        names = set()
        primary = self._primary_company_name(text)
        if primary:
            names.add(primary)
        for token in re.findall(r"\*\*([^*\n]{2,80})\*\*", text):
            match = re.match(
                r"([\u4e00-\u9fa5A-Za-z0-9（）()·. ]{2,48}?(?:股份有限公司|有限责任公司|集团有限公司|有限公司|集团|公司|银行|Ltd\.|Inc\.))",
                token.strip(),
            )
            if match:
                names.add(match.group(1).strip())
        for row in re.findall(r"^\|(.+)\|\s*$", text, re.M):
            for cell in row.split("|"):
                cleaned = re.sub(r"[*`]", "", cell).strip()
                if re.search(r"(?:股份有限公司|有限责任公司|集团有限公司|有限公司|集团|公司|银行|Ltd\.|Inc\.)$", cleaned):
                    names.add(cleaned)
        for source_name, _, target_name, _, _ in self._extract_explicit_relations(text):
            for name in (source_name, target_name):
                cleaned = name.strip("，。；：:、*` ")
                if re.search(r"(?:股份有限公司|有限责任公司|集团有限公司|有限公司|集团|公司|银行|Ltd\.|Inc\.)$", cleaned):
                    names.add(cleaned)
        return sorted(
            (name for name in names if 2 <= len(name) <= 48 and self._is_valid_company_name(name)),
            key=len,
            reverse=True,
        )

    def _resolve_entity_name(self, name: str, canonical_names: list[str]) -> str:
        """把结构化标注中的简称解析为同一文档里的最长规范全称。"""
        cleaned = name.strip("，。；：:、*` ")
        configured = self.rules.resolve_entity_name(cleaned)
        if configured != cleaned:
            return configured
        alias = self._entity_alias(cleaned)
        if len(alias) < 2:
            return cleaned
        exact_alias_matches = [
            candidate
            for candidate in canonical_names
            if self._entity_alias(candidate) == alias
        ]
        if exact_alias_matches:
            return max(exact_alias_matches, key=len)
        if cleaned in canonical_names:
            return cleaned
        matches = [
            candidate
            for candidate in canonical_names
            if self._entity_alias(candidate).startswith(alias)
            or alias.startswith(self._entity_alias(candidate))
        ]
        return min(matches, key=len) if matches else cleaned

    def _is_valid_company_name(self, name: str) -> bool:
        """排除“上市公司”等描述词，避免生成伪企业节点。"""
        cleaned = name.strip()
        if cleaned in {"参股公司", "上市公司", "持有公司", "控股公司", "本报告数据基于公司"}:
            return False
        return "个人风险" not in cleaned and "传导路径" not in cleaned

    def _extract_company_names(self, text: str) -> list[str]:
        """聚合规范名和关系端点，形成最终需要入图的企业名称集合。"""
        canonical_names = self._extract_canonical_company_names(text)
        names = {self._resolve_entity_name(name, canonical_names) for name in canonical_names}
        for source_name, _, target_name, _, _ in self._extract_explicit_relations(text):
            names.update(
                [
                    self._resolve_entity_name(source_name, canonical_names),
                    self._resolve_entity_name(target_name, canonical_names),
                ]
            )
        return sorted(
            name for name in names if 2 <= len(name) <= 36 and self._is_valid_company_name(name)
        )[:100]

    def _extract_person_names(self, text: str) -> set[str]:
        """从人物、任职和控制人描述中识别姓名，避免把人物错误建成公司节点。"""
        names = {
            match.group(1).strip()
            for match in re.finditer(
                r"(?:^|\n)\s*[-*]\s*\*\*([\u4e00-\u9fa5]{2,4})\*\*[：:]",
                text,
            )
        }
        names.update(
            match.group(1).strip()
            for match in re.finditer(r"实际控制人为\*{0,2}([\u4e00-\u9fa5]{2,4})\*{0,2}", text)
        )
        names.update(
            match.group(1).strip()
            for match in re.finditer(
                r"(?:总经理|董事长|派驻代表)\s*\*{0,2}([\u4e00-\u9fa5]{2,4})\*{0,2}",
                text,
            )
        )
        return names

    def _entity_tokens(self, text: str) -> tuple[list[str], dict[str, str]]:
        """收集全称、简称、加粗实体和引号实体，供自然语言关系句式统一匹配。"""
        aliases: dict[str, str] = {}
        full_name_pattern = (
            r"[\u4e00-\u9fa5A-Za-z0-9（）()·.]{2,48}?"
            r"(?:股份有限公司|有限责任公司|集团有限公司|有限公司|银行|基金|资本|研究中心)"
        )
        full_names = {match.group(0).strip() for match in re.finditer(full_name_pattern, text)}
        declaration_name_pattern = (
            r"[\u4e00-\u9fa5A-Za-z0-9（）()·.]{2,48}?"
            r"(?:股份有限公司|有限责任公司|集团有限公司|有限公司|集团|公司|银行|基金|资本|研究中心)"
        )
        for match in re.finditer(
            rf"(?P<full>{declaration_name_pattern})\*{{0,2}}\s*[（(]\s*简称[：:\s]*"
            rf"[‘’“\"']?(?P<alias>[^）)‘’“\"'，,]{{2,24}})",
            text,
        ):
            full_name = match.group("full").strip()
            full_names.add(full_name)
            aliases[match.group("alias").strip()] = full_name
        for match in re.finditer(
            rf"(?P<full>{full_name_pattern})\*{{0,2}}\s*[（(]\s*简称[：:\s]*[‘’“\"']?(?P<alias>[^）)‘’“\"'，,]{{2,24}})",
            text,
        ):
            aliases[match.group("alias").strip()] = match.group("full").strip()
        for full_name in full_names:
            short = self._entity_alias(full_name)
            if len(short) >= 2:
                aliases.setdefault(short, full_name)

        tokens = set(full_names)
        tokens.update(aliases)
        tokens.update(self._extract_person_names(text))
        for match in re.finditer(r"\*\*([^*\n]{2,48})\*\*", text):
            token = match.group(1).strip(" ：:，,。.;；")
            if not re.search(r"(?:担保|股权|贷款|比例|风险|同比|股份)$", token):
                tokens.add(token)
        for match in re.finditer(r"[“\"]([^“\"\n]{2,40})[”\"]", text):
            token = match.group(1).strip()
            if any(word in token for word in ("公司", "集团", "基金", "资本", "中心", "投资", "光电", "金属", "产业")):
                tokens.add(token)
        primary = self._primary_company_name(text)
        if primary:
            tokens.add(primary)
        cleaned = [
            token for token in tokens
            if 2 <= len(token) <= 48
            and self._is_valid_company_name(token)
            and not token.startswith(("测试重点", "证据来源", "新闻来源"))
            and not any(
                phrase in token
                for phrase in (
                    "本报告", "数据基于", "持有公司", "为星", "向工商", "向中国", "为本次", "提供担保"
                )
            )
            and not re.fullmatch(r"\d+(?:\.\d+)?%", token)
        ]
        return sorted(set(cleaned), key=len, reverse=True), aliases

    def _extract_risk_annotations(self, text: str, canonical_names: list[str]) -> dict[str, dict]:
        """从明确数值风险描述中提取可审计指标，不根据模糊语气猜测风险。"""
        annotations: dict[str, dict] = {}

        def record(raw_name: str, metric: str, value: float, label: str, threshold: float) -> None:
            name = self._resolve_entity_name(raw_name.strip("* `“”\"'"), canonical_names)
            if value < threshold:
                return
            item = annotations.setdefault(name, {"risk_level": "high", "tags": [], "properties": {}})
            item["tags"].append(label)
            item["properties"][metric] = value

        for match in re.finditer(
            r"(?P<name>[\u4e00-\u9fa5A-Za-z0-9（）()·]{2,32})当前资产负债率达\s*\*{0,2}(?P<value>\d+(?:\.\d+)?)%",
            text,
        ):
            record(match.group("name"), "debt_ratio", float(match.group("value")), "高负债率", 80)
        for match in re.finditer(
            r"(?P<name>[\u4e00-\u9fa5A-Za-z0-9（）()·]{2,32})的对外担保余额已超过净资产的(?P<value>\d+(?:\.\d+)?)%",
            text,
        ):
            record(match.group("name"), "guarantee_to_net_assets", float(match.group("value")), "担保余额偏高", 50)
        return annotations

    def _extract_explicit_relations(self, text: str):
        """解析自然语言、结构化标注和供应商表格中的显式金融关系。"""
        company = r"([\u4e00-\u9fa5A-Za-z0-9（）()·]{2,32}(?:集团|公司|银行))"
        patterns = [
            (rf"{company}[^。\n]{{0,16}}持有{company}[^。\n]{{0,12}}?(\d+(?:\.\d+)?)%", RelationType.holds_share),
            (rf"{company}[^。\n]{{0,12}}(?:向|为){company}[^。\n]{{0,12}}(?:供应|供货)", RelationType.supplies_to),
            (rf"{company}[^。\n]{{0,12}}(?:为|向){company}[^。\n]{{0,12}}担保", RelationType.guarantee_for),
        ]
        results = []
        for pattern, relation_type in patterns:
            for match in re.finditer(pattern, text):
                groups = match.groups()
                weight = float(groups[2]) if len(groups) > 2 and groups[2] else None
                results.append((groups[0], relation_type, groups[1], weight, match.group(0)[:300]))

        # 基于文档内全称/简称词典匹配自然语言关系。旧实现要求两端都带公司后缀，
        # 会漏掉“星辰科技持有星辉半导体”这类报告中最常见的简称表达。
        tokens, aliases = self._entity_tokens(text)
        if tokens:
            token_pattern = "(?:" + "|".join(re.escape(token) for token in tokens) + ")"

            def append_match(match: re.Match, relation_type: RelationType, reverse: bool = False) -> None:
                if relation_type == RelationType.supplies_to and re.search(r"担保|保证", match.group(0)):
                    return
                source = aliases.get(match.group("source").strip(), match.group("source").strip())
                target = aliases.get(match.group("target").strip(), match.group("target").strip())
                if reverse:
                    source, target = target, source
                weight_text = match.groupdict().get("weight")
                weight = float(weight_text) if weight_text else None
                if source != target:
                    results.append((source, relation_type, target, weight, match.group(0)[:300]))

            natural_patterns = [
                (
                    rf"(?P<source>{token_pattern})[^。；\n]{{0,12}}持有[‘’“\"'*`\s]*?(?P<target>{token_pattern})"
                    rf"[^。；\n]{{0,20}}?(?P<weight>\d+(?:\.\d+)?)%",
                    RelationType.holds_share,
                    False,
                ),
                (
                    rf"(?P<target>{token_pattern})\*{{0,2}}\s*[（(][^）)\n]{{0,8}}(?P<source>{token_pattern})持股"
                    rf"[^）)\n]{{0,8}}?(?P<weight>\d+(?:\.\d+)?)%",
                    RelationType.holds_share,
                    False,
                ),
                (
                    rf"(?P<source>{token_pattern})(?:个人)?为(?P<target>{token_pattern})"
                    rf"[^。；\n]{{0,100}}?(?:担保|保证)",
                    RelationType.guarantee_for,
                    False,
                ),
                (
                    rf"(?P<source>{token_pattern})(?:是|为)(?P<target>{token_pattern})"
                    rf"[^。；\n]{{0,36}}供应商",
                    RelationType.supplies_to,
                    False,
                ),
                (
                    rf"(?P<source>{token_pattern})[^\u4e00-\u9fa5A-Za-z0-9]{{0,4}}(?:向|为)(?P<target>{token_pattern})"
                    rf"[^。；\n]{{0,36}}(?:供应|供货|提供[^。；\n]{{0,16}}(?:组件|材料|零部件|产品|货物|结构件|模具|颗粒))",
                    RelationType.supplies_to,
                    False,
                ),
                (
                    rf"(?P<target>{token_pattern})[^。；\n]{{0,28}}(?:采购自|供应商为)"
                    rf"\*{{0,2}}(?P<source>{token_pattern})\*{{0,2}}",
                    RelationType.supplies_to,
                    False,
                ),
                (
                    rf"(?P<target>{token_pattern})\*{{0,2}}的[^。；\n]{{0,30}}供应商为\s*\*{{0,2}}(?P<source>{token_pattern})\*{{0,2}}",
                    RelationType.supplies_to,
                    False,
                ),
                (
                    rf"(?P<target>{token_pattern})[^。；\n]{{0,64}}来自\*{{0,2}}(?P<source>{token_pattern})\*{{0,2}}",
                    RelationType.supplies_to,
                    False,
                ),
                (
                    rf"(?P<source>{token_pattern})[^。；\n]{{0,24}}收购(?P<target>{token_pattern})"
                    rf"[^。；\n]{{0,30}}?(?P<weight>\d+(?:\.\d+)?)%",
                    RelationType.holds_share,
                    False,
                ),
                (
                    rf"(?P<target>{token_pattern})[^。；\n]{{0,20}}成为(?P<source>{token_pattern})"
                    rf"[^。；\n]{{0,12}}全资子公司",
                    RelationType.owns,
                    False,
                ),
                (
                    rf"(?P<source>{token_pattern})[^。；\n]{{0,20}}(?:下属)?全资子公司[‘’“\"'*`\s]*?(?P<target>{token_pattern})",
                    RelationType.owns,
                    False,
                ),
            ]
            for pattern, relation_type, reverse in natural_patterns:
                for match in re.finditer(pattern, text):
                    append_match(match, relation_type, reverse)

            # 表格或正文中的“由 A 供应”省略了采购方，默认连接到报告主体企业。
            primary = self._primary_company_name(text)
            if primary:
                for match in re.finditer(rf"由\*{{0,2}}(?P<source>{token_pattern})\*{{0,2}}供应", text):
                    source = aliases.get(match.group("source").strip(), match.group("source").strip())
                    if source != primary:
                        results.append(
                            (source, RelationType.supplies_to, primary, None, match.group(0)[:300])
                        )

            # “主要客户包括 A 和 B”可能在一句话中列出多个客户，逐个建立客户关系。
            for match in re.finditer(
                rf"(?P<target>{token_pattern})[^。；\n]{{0,24}}主要客户包括(?P<body>[^。；\n]+)",
                text,
            ):
                target = aliases.get(match.group("target"), match.group("target"))
                for token in tokens:
                    if token in match.group("body"):
                        source = aliases.get(token, token)
                        if source != target:
                            results.append((source, RelationType.customer_of, target, None, match.group(0)[:300]))

            # 人物职务关系只在同一条人物描述中生成，避免把普通中文短语识别成人名。
            for person in self._extract_person_names(text):
                line_match = re.search(rf"\*\*{re.escape(person)}\*\*[：:](?P<body>[^\n]+)", text)
                if not line_match:
                    line_match = re.search(
                        rf"^(?P<body>[^\n]*\*{{0,2}}{re.escape(person)}\*{{0,2}}[^\n]*)$",
                        text,
                        re.M,
                    )
                if not line_match:
                    continue
                for token in tokens:
                    if token == person or token not in line_match.group("body"):
                        continue
                    target = aliases.get(token, token)
                    results.append((person, RelationType.employed_by, target, None, line_match.group(0)[:300]))

        for rule in self.rules.read().relation_mappings:
            if not rule.enabled:
                continue
            pattern = rf"{company}[^。\n]{{0,12}}{re.escape(rule.phrase)}[^。\n]{{0,12}}{company}"
            for match in re.finditer(pattern, text):
                source, target = match.groups()[:2]
                if rule.direction == "reverse":
                    source, target = target, source
                results.append((source, rule.relation_type, target, None, match.group(0)[:300]))

        relation_types = {
            "HOLDS_SHARE": RelationType.holds_share,
            "SUPPLIES_TO": RelationType.supplies_to,
            "CUSTOMER_OF": RelationType.customer_of,
            "GUARANTEE_FOR": RelationType.guarantee_for,
            "PERSONAL_GUARANTEE_FOR": RelationType.guarantee_for,
            "EMPLOYED_BY": RelationType.employed_by,
            "OWNS": RelationType.owns,
            "持股": RelationType.holds_share,
            "供应": RelationType.supplies_to,
            "客户": RelationType.customer_of,
            "担保": RelationType.guarantee_for,
            "担任职务": RelationType.employed_by,
            "实际控制": RelationType.owns,
        }
        annotation_pattern = re.compile(
            r"^\s*>\s*-\s*\((?P<source>.+?)\)\s*--\s*\[:(?P<type>[A-Z_\u4e00-\u9fa5]+)"
            r"(?:\{(?P<properties>[^}]*)\})?\]\s*--?>\s*\((?P<target>.+)\)"
            r"(?:\s*\[[^\n]*\])?\s*$",
            re.M,
        )
        for match in annotation_pattern.finditer(text):
            relation_type = relation_types.get(match.group("type").strip())
            if relation_type is None:
                continue
            properties = match.group("properties") or ""
            ratio = re.search(r"(?:ratio|比例)\s*[:：]\s*[\"'“”]?\s*(\d+(?:\.\d+)?)\s*%?", properties, re.I)
            weight = float(ratio.group(1)) if ratio else None
            results.append(
                (
                    match.group("source").strip(),
                    relation_type,
                    match.group("target").strip(),
                    weight,
                    match.group(0)[:300],
                )
            )

        primary_company = self._primary_company_name(text)
        if primary_company:
            supplier_section = re.search(
                r"(?:前五大供应商|主要供应商)(?P<body>.*?)(?=\n#{1,4}\s|\Z)",
                text,
                re.S,
            )
            if supplier_section:
                table_row = re.compile(
                    r"^\|\s*\d+\s*\|\s*(?P<supplier>[^|]+?)\s*\|\s*(?P<product>[^|]+?)\s*\|"
                    r"\s*\*{0,2}(?P<ratio>\d+(?:\.\d+)?)%\*{0,2}\s*\|.*$",
                    re.M,
                )
                for match in table_row.finditer(supplier_section.group("body")):
                    supplier = re.sub(r"[*`]", "", match.group("supplier")).strip()
                    supplier = aliases.get(supplier, supplier)
                    results.append(
                        (
                            supplier,
                            RelationType.supplies_to,
                            primary_company,
                            float(match.group("ratio")),
                            match.group(0)[:300],
                        )
                    )

            # 兼容不带“排名”列的 Markdown 表格。根据表头定位供应商和占比列，
            # 而不是依赖固定列顺序，适配 Unstructured 转换后的常见表格结构。
            table_lines = text.splitlines()
            for index, line in enumerate(table_lines):
                if not line.strip().startswith("|") or "供应商" not in line:
                    continue
                headers = [cell.strip() for cell in line.strip().strip("|").split("|")]
                supplier_index = next((i for i, value in enumerate(headers) if "供应商" in value), None)
                ratio_index = next((i for i, value in enumerate(headers) if "占比" in value or "比例" in value), None)
                if supplier_index is None:
                    continue
                for row in table_lines[index + 2:]:
                    if not row.strip().startswith("|"):
                        break
                    cells = [re.sub(r"[*`]", "", cell).strip() for cell in row.strip().strip("|").split("|")]
                    if supplier_index >= len(cells):
                        continue
                    supplier = aliases.get(cells[supplier_index], cells[supplier_index])
                    if not supplier or set(supplier) <= {"-", ":", " "}:
                        continue
                    weight = None
                    if ratio_index is not None and ratio_index < len(cells):
                        ratio = re.search(r"(\d+(?:\.\d+)?)%", cells[ratio_index])
                        weight = float(ratio.group(1)) if ratio else None
                    results.append(
                        (
                            supplier,
                            RelationType.supplies_to,
                            primary_company,
                            weight,
                            row[:300],
                        )
                    )

        deduplicated = {}
        for item in results:
            key = (item[0], item[1], item[2])
            current = deduplicated.get(key)
            if current is None or (current[3] is None and item[3] is not None):
                deduplicated[key] = item
        return list(deduplicated.values())[:100]

    def _primary_company_name(self, text: str) -> str | None:
        """从简称声明或一级标题识别报告主体企业。"""
        patterns = [
            r"([\u4e00-\u9fa5A-Za-z0-9（）()·.]{2,40}(?:股份有限公司|有限责任公司|集团有限公司|有限公司))\*{0,2}\s*（简称",
            r"^#\s*([^\n（(]{2,40}(?:股份有限公司|有限责任公司|集团有限公司|有限公司))",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.M)
            if match:
                return match.group(1).strip("*` ")
        return None

    def _evidence_excerpt(self, text: str, term: str) -> str:
        """截取实体附近原文，作为提及边的可读证据。"""
        index = text.find(term)
        if index < 0:
            return text[:300]
        return text[max(0, index - 80): index + len(term) + 180].strip()

    def _apply_configured_rules(self, payload: dict[str, list[dict]]) -> dict[str, list[dict]]:
        """合并别名节点并按已启用风险规则重新计算节点风险。"""
        id_map: dict[str, str] = {}
        merged_nodes: dict[str, dict] = {}
        risk_rank = {"normal": 0, "medium": 1, "high": 2}

        for raw in payload["nodes"]:
            node = dict(raw)
            properties = dict(node.get("properties") or {})
            if node.get("type") == EntityType.document.value:
                canonical_name = node["name"]
                new_id = node["id"]
            else:
                canonical_name = self.rules.resolve_entity_name(node["name"])
                new_id = self._stable_id(str(node["type"]).lower(), canonical_name)
            id_map[node["id"]] = new_id
            node["id"] = new_id
            node["name"] = canonical_name
            properties.setdefault("base_risk_level", node.get("risk_level", "normal"))
            node["properties"] = properties
            existing = merged_nodes.get(new_id)
            if existing is None:
                merged_nodes[new_id] = node
                continue
            existing["tags"] = list(dict.fromkeys([*(existing.get("tags") or []), *(node.get("tags") or [])]))
            existing["properties"] = {**node["properties"], **existing.get("properties", {})}
            if risk_rank.get(node.get("risk_level", "normal"), 0) > risk_rank.get(existing.get("risk_level", "normal"), 0):
                existing["risk_level"] = node["risk_level"]

        deduplicated_edges: dict[tuple, dict] = {}
        for raw in payload["edges"]:
            edge = dict(raw)
            edge["source"] = id_map.get(edge["source"], edge["source"])
            edge["target"] = id_map.get(edge["target"], edge["target"])
            if edge["source"] == edge["target"]:
                continue
            key = (edge["source"], edge["target"], edge["type"], edge.get("source_doc_id"))
            current = deduplicated_edges.get(key)
            if current is None or (current.get("weight") is None and edge.get("weight") is not None):
                deduplicated_edges[key] = edge

        nodes = list(merged_nodes.values())
        edges = list(deduplicated_edges.values())
        for node in nodes:
            node["risk_level"] = node.get("properties", {}).get("base_risk_level", "normal")
            node["tags"] = [tag for tag in node.get("tags", []) if not tag.startswith("风险规则：")]

        node_map = {node["id"]: node for node in nodes}
        for rule in self.rules.read().risk_rules:
            if not rule.enabled:
                continue
            candidates = [edge for edge in edges if rule.relation_type is None or edge["type"] == rule.relation_type.value]
            matched_ids: set[str] = set()
            if rule.metric == "relation_count":
                counts: dict[str, int] = {}
                for edge in candidates:
                    counts[edge["source"]] = counts.get(edge["source"], 0) + 1
                    counts[edge["target"]] = counts.get(edge["target"], 0) + 1
                matched_ids = {node_id for node_id, count in counts.items() if self._compare(count, rule.operator, rule.threshold)}
            else:
                for edge in candidates:
                    value = edge.get(rule.metric)
                    if value is not None and self._compare(float(value), rule.operator, rule.threshold):
                        matched_ids.update([edge["source"], edge["target"]])
            for node_id in matched_ids:
                node = node_map.get(node_id)
                if node is None or node.get("type") == EntityType.document.value:
                    continue
                if risk_rank[rule.risk_level] > risk_rank.get(node.get("risk_level", "normal"), 0):
                    node["risk_level"] = rule.risk_level
                node["tags"] = list(dict.fromkeys([*node.get("tags", []), f"风险规则：{rule.name}"]))
        return {"nodes": nodes, "edges": edges}

    @staticmethod
    def _compare(value: float, operator: str, threshold: float) -> bool:
        comparisons = {
            "gt": value > threshold,
            "gte": value >= threshold,
            "lt": value < threshold,
            "lte": value <= threshold,
            "eq": value == threshold,
        }
        return comparisons[operator]

    def _stable_id(self, namespace: str, value: str) -> str:
        """根据命名空间和规范文本生成可重复的实体/关系 ID。"""
        clean = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fa5]+", "-", value).strip("-").lower()
        return f"{namespace}-{clean[:48]}" if clean else f"{namespace}-{uuid4().hex[:12]}"

    def _relation_label(self, relation_type: RelationType, evidence: str = "") -> str:
        """把内部关系枚举转换成前端使用的中文标签。"""
        for rule in self.rules.read().relation_mappings:
            if rule.enabled and rule.relation_type == relation_type and rule.phrase in evidence:
                return rule.label or rule.phrase
        return {
            RelationType.holds_share: "持有股权",
            RelationType.supplies_to: "供应",
            RelationType.customer_of: "客户",
            RelationType.guarantee_for: "担保",
            RelationType.employed_by: "任职于",
            RelationType.owns: "控制",
        }.get(relation_type, relation_type.value)
