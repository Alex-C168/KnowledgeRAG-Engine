"""基于 LangGraph StateGraph 的文档入库工作流。

项目主链路（图谱抽取 → 向量索引 → 汇总）由 StateGraph 编排：
每个节点是一个可独立观测的状态，trace 记录每个节点的真实产出，
为后续接入检查点（断点续跑）和人工审核节点预留状态机骨架。
"""

from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from backend.app.models.financial import IngestionResult
from backend.app.services.document_rag_service import DocumentRAGService
from backend.app.services.financial_graph_service import FinancialGraphService


class IngestionState(TypedDict):
    """工作流状态：文档入图与索引的全量上下文。"""

    document_path: str
    display_name: str
    knowledge_base_id: str
    ingestion: IngestionResult | None
    rag_chunks: int
    rag_backend: str
    trace: list[str]


class DocumentIngestionWorkflow:
    """把文档入库编排为 LangGraph 状态图；复用现有服务作为节点实现。"""

    def __init__(self, graph_service: FinancialGraphService, rag_service: DocumentRAGService) -> None:
        self.graph_service = graph_service
        self.rag_service = rag_service
        self.app = self._build()

    def _build(self):
        """定义 状态图：extract_graph → index_vectors → summarize。"""
        builder = StateGraph(IngestionState)
        builder.add_node("extract_graph", self._extract_graph_node)
        builder.add_node("index_vectors", self._index_vectors_node)
        builder.add_node("summarize", self._summarize_node)
        builder.add_edge(START, "extract_graph")
        builder.add_edge("extract_graph", "index_vectors")
        builder.add_edge("index_vectors", "summarize")
        builder.add_edge("summarize", END)
        return builder.compile()

    def run(self, document_path: Path, display_name: str, knowledge_base_id: str) -> IngestionResult:
        """执行完整入库工作流，返回带可观测 trace 的抽取结果。"""
        initial: IngestionState = {
            "document_path": str(document_path),
            "display_name": display_name,
            "knowledge_base_id": knowledge_base_id,
            "ingestion": None,
            "rag_chunks": 0,
            "rag_backend": "local",
            "trace": [],
        }
        final_state = self.app.invoke(initial)
        result = final_state["ingestion"]
        if result is None:
            raise RuntimeError("入库工作流未产出抽取结果")
        result.rag_chunks_indexed = int(final_state["rag_chunks"])
        result.rag_backend = str(final_state["rag_backend"])
        result.trace = list(final_state["trace"])
        return result

    def _extract_graph_node(self, state: IngestionState) -> dict:
        """节点 1：解析文档并抽取实体、关系与证据写入图谱。"""
        ingestion = self.graph_service.ingest_document(
            Path(state["document_path"]),
            state["display_name"],
            state["knowledge_base_id"],
        )
        return {
            "ingestion": ingestion,
            "trace": [f"图谱抽取：新增 {ingestion.entities_created} 实体、{ingestion.relations_created} 关系"],
        }

    def _index_vectors_node(self, state: IngestionState) -> dict:
        """节点 2：重建该文档的 RAG 分块与向量索引（不可用时本地降级）。"""
        chunks, backend = self.rag_service.sync_document(
            Path(state["document_path"]),
            state["display_name"],
        )
        return {
            "rag_chunks": chunks,
            "rag_backend": backend,
            "trace": [*state["trace"], f"向量索引：{chunks} 个分块（{backend}）"],
        }

    def _summarize_node(self, state: IngestionState) -> dict:
        """节点 3：汇总工作流产出，确认状态一致。"""
        status = state["ingestion"].status if state["ingestion"] else "failed"
        return {
            "trace": [
                *state["trace"],
                f"工作流汇总：LangGraph 3 节点执行完成，状态 {status}",
            ],
        }
