"""通用知识库与检索分析服务的回归测试。"""

import json
from pathlib import Path

import pytest

from backend.app.models.financial import KnowledgeBaseInput
from backend.app.services.knowledge_base_service import KnowledgeBaseService
from backend.app.services.retrieval_analytics_service import RetrievalAnalyticsService


def test_knowledge_base_crud_and_document_count(tmp_path: Path) -> None:
    """知识库可创建和编辑，文档数量从真实伴随元数据计算。"""
    upload_dir = tmp_path / "documents"
    upload_dir.mkdir()
    service = KnowledgeBaseService(tmp_path / "data", upload_dir)

    created = service.create(KnowledgeBaseInput(name="产品知识库", description="产品资料"))
    document = upload_dir / "guide.md"
    document.write_text("产品使用说明", encoding="utf-8")
    document.with_name("guide.metadata.json").write_text(
        json.dumps({"knowledge_base_id": created.id}, ensure_ascii=False),
        encoding="utf-8",
    )

    current = next(item for item in service.list() if item.id == created.id)
    assert current.document_count == 1

    updated = service.update(created.id, KnowledgeBaseInput(name="产品中心", description="正式资料"))
    assert updated.name == "产品中心"
    with pytest.raises(ValueError, match="仍有文档"):
        service.delete(created.id)


def test_empty_knowledge_base_can_be_deleted(tmp_path: Path) -> None:
    service = KnowledgeBaseService(tmp_path / "data", tmp_path / "documents")
    created = service.create(KnowledgeBaseInput(name="临时知识库", description=""))

    service.delete(created.id)

    assert all(item.id != created.id for item in service.list())


def test_retrieval_analytics_aggregates_real_events(tmp_path: Path) -> None:
    """分析指标只由真实记录聚合，不生成虚构召回率。"""
    service = RetrievalAnalyticsService(tmp_path / "data")
    service.record("项目用了什么技术？", "document", "本地词法检索", 2, 120)
    service.record("A 与 B 有什么关系？", "graph", "知识图谱", 0, 80, success=False)

    summary = service.summary()

    assert summary.total_queries == 2
    assert summary.successful_queries == 1
    assert summary.sourced_queries == 1
    assert summary.average_duration_ms == 100
    assert summary.backend_counts == {"本地词法检索": 1, "知识图谱": 1}
    assert summary.recent_queries[0].question == "A 与 B 有什么关系？"
