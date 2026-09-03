"""LLM 结构化抽取与离线评测服务的回归测试。"""

import json
from pathlib import Path

import pytest

from backend.app.core.config import Settings
from backend.app.core.http_guard import llm_chat_endpoint, validate_outbound_url
from backend.app.services.document_rag_service import DocumentRAGService
from backend.app.services.evaluation_service import GoldenCase, RetrievalEvaluationService
from backend.app.services.financial_graph_service import FinancialGraphService


class FakeResponse:
    """模拟 OpenAI 兼容接口的响应。"""

    def __init__(self, content: str) -> None:
        self._content = content

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"choices": [{"message": {"content": self._content}}]}


def make_extraction_service(tmp_path: Path, enabled: bool) -> FinancialGraphService:
    return FinancialGraphService(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            upload_dir=tmp_path / "documents",
            neo4j_password="",
            qdrant_url="",
            llm_extraction_enabled=enabled,
        )
    )


def test_llm_extraction_adds_relations_regex_cannot_find(tmp_path: Path, monkeypatch) -> None:
    """LLM 抽取路径补充正则漏掉的关系；非法类型和幻觉实体被校验层拦截。"""
    service = make_extraction_service(tmp_path, enabled=True)
    document = tmp_path / "doc.md"
    document.write_text(
        "张三是星辰科技的高级管理人员，全面负责供应链业务。"
        "星辰科技向新星半导体供应驱动芯片，双方保持长期合作。",
        encoding="utf-8",
    )
    llm_payload = json.dumps([
        {"source": "张三", "target": "星辰科技", "relation_type": "EMPLOYED_BY", "weight": None, "evidence": "张三是星辰科技的高级管理人员。"},
        {"source": "星辰科技", "target": "幻影公司", "relation_type": "SUPPLIES_TO", "weight": None, "evidence": "幻影公司向星辰科技供应。"},
        {"source": "星辰科技", "target": "新星半导体", "relation_type": "NOT_A_TYPE", "weight": None, "evidence": "无效类型。"},
    ], ensure_ascii=False)

    def fake_post(*args, **kwargs):
        return FakeResponse(llm_payload)

    monkeypatch.setattr("backend.app.services.financial_graph_service.httpx.post", fake_post)
    result = service.ingest_document(document, "doc.md")
    graph = service.graph()

    names = {node.name for node in graph.nodes}
    assert any(edge.type.value == "EMPLOYED_BY" for edge in graph.edges)
    assert "幻影公司" not in names
    assert all(edge.type.value != "NOT_A_TYPE" for edge in graph.edges)
    assert result.entities_created >= 2


def test_llm_extraction_disabled_by_default(tmp_path: Path, monkeypatch) -> None:
    """默认关闭 LLM 抽取；关闭时绝不发起网络请求。"""
    def fail_post(*args, **kwargs):
        raise AssertionError("抽取关闭时不应调用模型")

    monkeypatch.setattr("backend.app.services.financial_graph_service.httpx.post", fail_post)
    service = make_extraction_service(tmp_path, enabled=False)
    document = tmp_path / "doc.md"
    document.write_text("星辰科技的核心供应商是晶源材料科技有限公司。", encoding="utf-8")

    result = service.ingest_document(document, "doc.md")

    assert result.status == "completed"


def test_llm_extraction_network_failure_keeps_regex_result(tmp_path: Path, monkeypatch) -> None:
    """模型不可用时抽取静默回退，正则+词典结果照常入图。"""
    def fail_post(*args, **kwargs):
        raise ConnectionError("model down")

    monkeypatch.setattr("backend.app.services.financial_graph_service.httpx.post", fail_post)
    service = make_extraction_service(tmp_path, enabled=True)
    document = tmp_path / "doc.md"
    document.write_text("甲辰集团持有乙卯集团 30% 股权，相关变动已公告。", encoding="utf-8")

    result = service.ingest_document(document, "doc.md")
    graph = service.graph()

    assert result.status == "completed"
    assert any(edge.type.value == "HOLDS_SHARE" for edge in graph.edges)


def make_evaluation_service(tmp_path: Path) -> RetrievalEvaluationService:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "eval-data",
        upload_dir=tmp_path / "documents",
        qdrant_url="",
        llm_api_base="",
        rag_chunk_size=200,
        rag_chunk_overlap=40,
    )
    return RetrievalEvaluationService(settings)


def test_evaluation_report_measures_recall_citations_and_degradation(tmp_path: Path) -> None:
    """评测报告应量化关键词召回、引用序号有效性和降级率。"""
    service = make_evaluation_service(tmp_path)
    document = tmp_path / "doc.md"
    document.write_text(
        "星辰科技的核心供应商是晶源材料科技有限公司。\n\n晶源材料供应柔性显示模组。",
        encoding="utf-8",
    )
    service.rag_service.sync_document(document, "评测文档.md")
    cases = [
        GoldenCase(question="星辰科技的核心供应商是谁", expected_keywords=["晶源材料"]),
        GoldenCase(question="量子计算机的进展如何", expected_keywords=["量子计算"]),
    ]

    report = service.run(cases)

    assert report.total_cases == 2
    assert report.cases[0].keyword_recall == 1.0
    assert report.cases[0].full_hit is True
    assert report.cases[1].keyword_recall == 0.0
    assert report.cases[1].citations_valid is None
    # 无对话模型环境：命中来源的用例走抽取式降级（自带有效 [N] 序号），
    # 完全无召回的用例提前返回，不计为降级。
    assert report.cases[0].degraded is True
    assert report.degrade_rate == 0.5
    assert report.citation_validity == 1.0
    assert 0.0 <= report.keyword_recall <= 1.0


def test_parse_relation_rows_supports_object_array_and_fence() -> None:
    """v2 提示词的 {"relations": [...]} 对象、裸数组与围栏包裹形态都能解析。"""
    parse = FinancialGraphService._parse_relation_rows
    assert parse('{"relations": [{"source": "a", "target": "b"}]}') == [{"source": "a", "target": "b"}]
    assert parse('```json\n[{"source": "a", "target": "b"}]\n```') == [{"source": "a", "target": "b"}]
    assert parse("模型输出了一段解释文字") == []
    assert parse('{"relations": null}') == []


def test_outbound_url_guard_blocks_metadata_and_allows_local_ollama() -> None:
    """SSRF 基线：本机 Ollama 可用；云元数据与非法协议被阻断。"""
    assert llm_chat_endpoint("http://localhost:11434/v1/") == "http://localhost:11434/v1/chat/completions"
    assert validate_outbound_url("http://192.168.1.10:8000/v1")
    with pytest.raises(ValueError):
        validate_outbound_url("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValueError):
        validate_outbound_url("ftp://example.com/v1")


def test_outbound_url_guard_can_deny_private_endpoints() -> None:
    """接云端模型时关闭私网放行，环回/私网地址被拒绝。"""
    with pytest.raises(ValueError):
        validate_outbound_url("http://127.0.0.1:11434/v1", allow_private=False)
    with pytest.raises(ValueError):
        validate_outbound_url("http://192.168.1.10:8000/v1", allow_private=False)


def test_evaluation_loads_golden_set_from_disk(tmp_path: Path) -> None:
    """标注集文件按 JSON 行读取并可被评测服务直接执行。"""
    service = make_evaluation_service(tmp_path)
    golden = tmp_path / "golden.json"
    golden.write_text(
        json.dumps([{"question": "供应商是谁", "expected_keywords": ["晶源材料"]}], ensure_ascii=False),
        encoding="utf-8",
    )

    cases = service.load_golden_set(golden)

    assert len(cases) == 1
    assert cases[0].expected_keywords == ["晶源材料"]
