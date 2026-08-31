"""LangGraph 文档入库工作流回归测试：节点编排、可观测 trace 与幂等性。"""

from pathlib import Path

from backend.app.core.config import Settings
from backend.app.services.document_rag_service import DocumentRAGService
from backend.app.services.financial_graph_service import FinancialGraphService
from backend.app.services.ingestion_workflow import DocumentIngestionWorkflow


def make_workflow(tmp_path: Path) -> tuple[DocumentIngestionWorkflow, FinancialGraphService, DocumentRAGService]:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        upload_dir=tmp_path / "documents",
        neo4j_password="",
        qdrant_url="",
        llm_extraction_enabled=False,
    )
    graph_service = FinancialGraphService(settings)
    rag_service = DocumentRAGService(settings)
    return DocumentIngestionWorkflow(graph_service, rag_service), graph_service, rag_service


def test_workflow_orchestrates_extraction_and_indexing(tmp_path: Path) -> None:
    """工作流应产出实体/关系统计、RAG 分块和逐节点可观测 trace。"""
    workflow, graph_service, rag_service = make_workflow(tmp_path)
    document = tmp_path / "doc.md"
    document.write_text("甲辰公司向乙卯公司供应核心芯片。", encoding="utf-8")

    result = workflow.run(document, "工作流文档.md", "default")

    assert result.status == "completed"
    assert result.entities_created >= 2
    assert result.relations_created >= 1
    assert result.rag_chunks_indexed >= 1
    assert result.rag_backend == "local"
    assert len(result.trace) == 3
    assert result.trace[0].startswith("图谱抽取：")
    assert result.trace[1].startswith("向量索引：")
    assert "LangGraph" in result.trace[2]
    # 工作流产出与直接调用服务一致：图谱和 RAG 索引都真实落盘。
    assert graph_service.graph().edges
    assert rag_service.document_chunks("工作流文档.md")


def test_workflow_reruns_replace_previous_results(tmp_path: Path) -> None:
    """同名文档重复执行工作流时替换旧抽取结果，不产生重复实体。"""
    workflow, graph_service, _ = make_workflow(tmp_path)
    document = tmp_path / "doc.md"
    document.write_text("甲辰公司向乙卯公司供应核心芯片。", encoding="utf-8")

    workflow.run(document, "重跑文档.md", "default")
    names_after_first = {node.name for node in graph_service.graph().nodes}
    workflow.run(document, "重跑文档.md", "default")
    names_after_second = {node.name for node in graph_service.graph().nodes}

    assert names_after_first == names_after_second
    graph = graph_service.graph()
    assert sum(1 for node in graph.nodes if node.type.value == "Company") == 2
