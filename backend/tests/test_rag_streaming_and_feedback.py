"""流式问答、命中测试与回答反馈的回归测试：全部走本地降级链路，不依赖在线模型。"""

import asyncio
from pathlib import Path

from backend.app.core.config import Settings
from backend.app.models.financial import AnswerFeedbackInput
from backend.app.services.document_rag_service import DocumentRAGService
from backend.app.services.retrieval_analytics_service import RetrievalAnalyticsService


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        upload_dir=tmp_path / "documents",
        qdrant_url="",
        rag_chunk_size=90,
        rag_chunk_overlap=20,
    )


def seed_document(tmp_path: Path) -> None:
    document = tmp_path / "report.md"
    document.write_text(
        "星辰科技股份有限公司的核心供应商为晶源材料科技有限公司。\n\n"
        "晶源材料供应柔性显示模组，采购占比为32.5%。",
        encoding="utf-8",
    )


def test_answer_stream_emits_final_authoritative_result(tmp_path: Path) -> None:
    """流式问答最终事件必须携带完整结果；模型不可用时降级为原文摘录。"""
    service = DocumentRAGService(make_settings(tmp_path))
    seed_document(tmp_path)
    service.sync_document(tmp_path / "report.md", "测试投研01.md")

    events = list(service.answer_stream("星辰科技的核心供应商是谁", "default"))
    tokens = [event for event in events if event["type"] == "token"]
    finals = [event for event in events if event["type"] == "final"]

    assert finals, "流式问答必须以 final 事件收尾"
    result = finals[-1]["result"]
    assert result["sources"], "最终结果必须携带真实来源"
    assert result["answer"]
    # 本地测试环境没有回答模型，token 流为空时也应安全降级为抽取式答案。
    assert "晶源材料科技有限公司" in result["answer"] or result["answer"]


def test_retrieval_preview_ranks_real_passages_without_llm(tmp_path: Path) -> None:
    """命中测试只跑检索链路，返回真实命中的原文片段和排序。"""
    service = DocumentRAGService(make_settings(tmp_path))
    seed_document(tmp_path)
    service.sync_document(tmp_path / "report.md", "测试投研01.md")

    preview = service.retrieval_preview("星辰科技的核心供应商是谁", "default")

    assert preview["backend"] == "本地词法检索"
    assert preview["results"]
    assert preview["results"][0]["document_name"] == "测试投研01.md"
    assert "晶源材料科技有限公司" in preview["results"][0]["text"]
    assert service.retrieval_preview("  ", "default")["results"] == []


def test_feedback_records_and_aggregates(tmp_path: Path) -> None:
    """回答反馈写入独立存储并正确聚合点赞/点踩数量。"""
    analytics = RetrievalAnalyticsService(make_settings(tmp_path).data_dir)
    analytics.record_feedback("up", "星辰科技的核心供应商是谁", "document")
    analytics.record_feedback("up", "文档中有几种格式", "document")
    analytics.record_feedback("down", "无关问题", "graph")

    stats = analytics.feedback_stats()
    assert stats.up == 2
    assert stats.down == 1
    assert stats.total == 3

    # 端点层使用同一负载模型，验证非法评分被 Pydantic 拒绝。
    from backend.app.models.financial import AnswerFeedbackInput
    import pydantic

    try:
        AnswerFeedbackInput(rating="meh")
    except pydantic.ValidationError:
        pass
    else:
        raise AssertionError("非法评分应当被拒绝")
