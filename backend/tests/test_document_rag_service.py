"""基础 RAG 服务回归测试：本地索引、检索命中和文档删除。"""

from pathlib import Path

from backend.app.core.config import Settings
from backend.app.models.financial import EvidenceItem
from backend.app.services.document_rag_service import DocumentRAGService


def make_service(tmp_path: Path) -> DocumentRAGService:
    """构造不依赖 Ollama 或 Qdrant 的本地降级测试服务。"""
    return DocumentRAGService(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            upload_dir=tmp_path / "documents",
            qdrant_url="",
            rag_chunk_size=90,
            rag_chunk_overlap=20,
        )
    )


def test_document_rag_indexes_and_retrieves_real_source(tmp_path: Path) -> None:
    """本地向量服务不可用时，词法检索仍只返回真实上传文档片段。"""
    service = make_service(tmp_path)
    document = tmp_path / "report.md"
    document.write_text(
        "星辰科技股份有限公司的核心供应商为晶源材料科技有限公司。\n\n"
        "晶源材料供应柔性显示模组，采购占比为32.5%。",
        encoding="utf-8",
    )

    chunks, backend = service.sync_document(document, "测试投研01.md")
    records, retrieval_backend = service._retrieve("星辰科技的核心供应商是谁")

    assert chunks >= 1
    assert backend == "local"
    assert retrieval_backend == "本地词法检索"
    assert records
    assert {item["document_name"] for item in records} == {"测试投研01.md"}
    assert "晶源材料科技有限公司" in records[0]["text"]


def test_document_rag_removes_deleted_document_chunks(tmp_path: Path) -> None:
    """文档删除后，本地 RAG 索引中不应继续返回该文档的过期内容。"""
    service = make_service(tmp_path)
    document = tmp_path / "report.md"
    document.write_text("瑞达新材料的主营业务是光伏材料。", encoding="utf-8")

    service.sync_document(document, "瑞达研究.md")
    service.remove_document("瑞达研究.md")
    records, _ = service._retrieve("瑞达新材料主营业务")

    assert records == []


def test_document_center_can_read_indexed_chunks(tmp_path: Path) -> None:
    """文档中心查看分块时返回顺序稳定的真实索引内容。"""
    service = make_service(tmp_path)
    document = tmp_path / "report.md"
    document.write_text("第一段介绍知识检索。\n\n第二段介绍证据链和引用来源。", encoding="utf-8")

    count, _ = service.sync_document(document, "知识平台.md")
    chunks = service.document_chunks("知识平台.md")

    assert len(chunks) == count
    assert [chunk.chunk_index for chunk in chunks] == list(range(count))
    assert "知识检索" in chunks[0].text


def test_document_rag_limits_evidence_to_explicit_document_name(tmp_path: Path) -> None:
    """问题写出文件名时，不得把其他文档的相似片段带入回答上下文。"""
    service = make_service(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    first.write_text("星辰科技的核心供应商是晶源材料。", encoding="utf-8")
    second.write_text("瑞达新材的核心供应商是燕山石化。", encoding="utf-8")
    service.sync_document(first, "测试投研01.md")
    service.sync_document(second, "测试投研02.md")

    records, _ = service._retrieve("测试投研01中核心供应商是谁")
    limited = service._limit_to_mentioned_documents("测试投研01中核心供应商是谁", records)

    assert limited
    assert {item["document_name"] for item in limited} == {"测试投研01.md"}


def test_document_rag_isolates_knowledge_bases(tmp_path: Path) -> None:
    """同一个查询只能召回当前知识库的文档分块。"""
    service = make_service(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    first.write_text("产品采用 FastAPI 和 Vue。", encoding="utf-8")
    second.write_text("产品采用 Django 和 React。", encoding="utf-8")
    first.with_name("first.metadata.json").write_text('{"knowledge_base_id":"kb-a"}', encoding="utf-8")
    second.with_name("second.metadata.json").write_text('{"knowledge_base_id":"kb-b"}', encoding="utf-8")
    service.sync_document(first, "A.md")
    service.sync_document(second, "B.md")

    records, _ = service._retrieve("产品采用什么技术", "kb-a")

    assert records
    assert {item["document_name"] for item in records} == {"A.md"}
    assert all(item["knowledge_base_id"] == "kb-a" for item in records)


def test_document_rag_limits_retrieval_to_selected_documents(tmp_path: Path) -> None:
    """用户多选文档后，召回与证据不得包含同知识库内未选文件。"""
    service = make_service(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    third = tmp_path / "third.md"
    first.write_text("甲项目使用 FastAPI。", encoding="utf-8")
    second.write_text("乙项目使用 Django。", encoding="utf-8")
    third.write_text("丙项目使用 Flask。", encoding="utf-8")
    service.sync_document(first, "01.md")
    service.sync_document(second, "02.md")
    service.sync_document(third, "03.md")

    records, _ = service._retrieve("项目使用什么技术", "default", ["02.md", "03.md"])

    assert records
    assert {item["document_name"] for item in records} == {"02.md", "03.md"}


def test_mode_inventory_uses_explicit_multi_document_scope(tmp_path: Path) -> None:
    """显式多选文档时，结构统计应按所选文件分别汇总。"""
    service = make_service(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    third = tmp_path / "third.md"
    first.write_text("###### 架构师模式\n", encoding="utf-8")
    second.write_text("###### 调试模式\n", encoding="utf-8")
    third.write_text("###### 审计模式\n", encoding="utf-8")
    service.sync_document(first, "01.md")
    service.sync_document(second, "02.md")
    service.sync_document(third, "03.md")

    result = service._answer_mode_inventory("所选文档中有几种模式", "default", ["02.md", "03.md"])

    assert result is not None
    assert result[0].startswith("指定文档中共识别到 2 种模式")
    assert "调试模式" in result[0]
    assert "审计模式" in result[0]
    assert "架构师模式" not in result[0]


def test_third_party_chat_provider_keeps_local_embedding_collection(tmp_path: Path) -> None:
    """第三方只负责对话生成，文档向量始终复用本地 bge-m3 集合。"""
    local = make_service(tmp_path)
    external = DocumentRAGService(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "external-data",
            upload_dir=tmp_path / "documents",
            embedding_model="text-embedding-3-small",
            ollama_embedding_model="bge-m3",
        )
    )

    assert local._collection_name() == "knowledgerag_document_chunks"
    assert external._collection_name() == "knowledgerag_document_chunks"


def test_document_rag_counts_markdown_modes_across_chunks(tmp_path: Path) -> None:
    """结构统计应扫描完整文档，不能因 Top-K 或分块边界漏掉模式标题。"""
    service = make_service(tmp_path)
    document = tmp_path / "prompt.md"
    document.write_text(
        "# Prompt 集合\n\n###### 架构师模式\n\n" + "架构说明。" * 30
        + "\n\n###### 代码审计模式\n\n" + "审计说明。" * 30
        + "\n\n###### 调试专家模式\n\n排查问题。",
        encoding="utf-8",
    )
    service.sync_document(document, "prompt.md")

    response = service.answer("文档中有几种模式")

    assert response.answer.startswith("文档中共有 3 种模式")
    assert "架构师模式" in response.answer
    assert "代码审计模式" in response.answer
    assert "调试专家模式" in response.answer
    assert response.generation_backend == "确定性结构统计"
    assert len(response.sources) == 1
    assert "###### 架构师模式" in response.sources[0].excerpt


def test_mode_inventory_requires_single_document_without_explicit_name(tmp_path: Path) -> None:
    """知识库包含多文档时，泛指“文档中”不应擅自把所有文件合并计数。"""
    service = make_service(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    first.write_text("###### 架构师模式\n\n说明", encoding="utf-8")
    second.write_text("###### 调试模式\n\n说明", encoding="utf-8")
    service.sync_document(first, "A.md")
    service.sync_document(second, "B.md")

    assert service._answer_mode_inventory("文档中有几种模式", "default") is None
    explicit = service._answer_mode_inventory("A.md 中有几种模式", "default")
    assert explicit is not None
    assert explicit[0].startswith("文档中共有 1 种模式")


def test_inline_citation_validation_and_index_alignment(tmp_path: Path, monkeypatch) -> None:
    """行内引用序号必须落在真实来源范围内，sources 携带稳定的 1 起 index。"""
    def fail_network(*args, **kwargs):
        raise AssertionError("单元测试不应真实调用回答模型")

    monkeypatch.setattr("backend.app.services.document_rag_service.httpx.post", fail_network)
    service = make_service(tmp_path)
    document = tmp_path / "report.md"
    document.write_text("星辰科技的核心供应商是晶源材料。\n\n晶源材料主营柔性显示材料。", encoding="utf-8")
    service.sync_document(document, "引用测试.md")

    records, _ = service._retrieve("星辰科技的核心供应商是谁")
    sources = [
        EvidenceItem(document_id=item["id"], title=item["document_name"], excerpt=item["text"])
        for item in records
    ]
    for position, source in enumerate(sources, start=1):
        source.index = position

    assert not service._citations_out_of_range("晶源材料是核心供应商 [1]。", len(sources))
    assert not service._citations_out_of_range("结论见 [来源 1]。", len(sources))
    assert service._citations_out_of_range("编造的引用 [9]。", len(sources))
    assert service._citation_numbers("结论 [1]，补充 [2][2]。") == [1, 2, 2]

    answer, backend = service._generate_answer("星辰科技的核心供应商是谁", sources)
    if "LLM" in backend:
        for number in service._citation_numbers(answer):
            assert 1 <= number <= len(sources)
    else:
        # 降级罗列也带来源序号，保证前端引用徽标始终可用。
        assert answer.startswith("未能连接回答模型")


def test_answer_sources_carry_stable_index(tmp_path: Path, monkeypatch) -> None:
    """完整 answer() 返回的每个来源都有与展示序号一致的 index。"""
    def fail_network(*args, **kwargs):
        raise ConnectionError("单元测试不访问外部服务")

    monkeypatch.setattr("backend.app.services.document_rag_service.httpx.post", fail_network)
    service = make_service(tmp_path)
    document = tmp_path / "report.md"
    document.write_text("第一段介绍知识检索。\n\n第二段介绍证据链。", encoding="utf-8")
    service.sync_document(document, "索引测试.md")

    response = service.answer("介绍知识检索")

    assert response.sources
    assert [source.index for source in response.sources] == list(range(1, len(response.sources) + 1))


def test_reciprocal_rank_fusion_prefers_multi_list_hits() -> None:
    """RRF 融合应把同时被多路召回命中的分块排到最前。"""
    lexical = [
        {"document_name": "d1", "text": "甲"},
        {"document_name": "d1", "text": "乙"},
    ]
    vector = [
        {"document_name": "d1", "text": "乙"},
        {"document_name": "d1", "text": "丙"},
    ]

    merged = DocumentRAGService._reciprocal_rank_fusion(lexical, vector)

    assert [item["text"] for item in merged] == ["乙", "甲", "丙"]


def make_vector_service(tmp_path: Path, hyde: bool) -> DocumentRAGService:
    """构造配置了 Qdrant 地址的 RAG 服务，用于验证重排和改写链路。"""
    return DocumentRAGService(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "vector-data",
            upload_dir=tmp_path / "documents",
            qdrant_url="http://qdrant:6333",
            rag_chunk_size=90,
            rag_chunk_overlap=20,
            rag_hyde_enabled=hyde,
        )
    )


def test_retrieve_fuses_lexical_and_vector_with_rrf(tmp_path: Path, monkeypatch) -> None:
    """向量路可用时，检索后端应标记 RRF 重排且不含 HyDE 标注。"""
    service = make_vector_service(tmp_path, hyde=False)
    document = tmp_path / "report.md"
    document.write_text("星辰科技的核心供应商是晶源材料科技有限公司。", encoding="utf-8")
    service.sync_document(document, "混合检索.md")

    def fake_embed(texts):
        return [[0.1] * 4]

    def fake_query(vector, knowledge_base_id="default", document_names=None, limit=None):
        return [
            {"id": "v1", "document_name": "混合检索.md", "path": "", "chunk_index": "1",
             "text": "晶源材料供应柔性显示模组，采购占比为32.5%。", "knowledge_base_id": "default"},
            {"id": "v2", "document_name": "混合检索.md", "path": "", "chunk_index": "0",
             "text": "星辰科技的核心供应商是晶源材料科技有限公司。", "knowledge_base_id": "default"},
        ]

    monkeypatch.setattr(service, "_embed", fake_embed)
    monkeypatch.setattr(service, "_query_qdrant", fake_query)

    records, backend = service._retrieve("星辰科技的核心供应商是谁")

    assert "RRF 重排" in backend
    assert "HyDE" not in backend
    assert records
    # 词法与向量两路都命中的分块应排在只被单路命中的分块之前。
    assert records[0]["text"].startswith("星辰科技的核心供应商")


def test_retrieve_uses_hyde_text_for_embedding(tmp_path: Path, monkeypatch) -> None:
    """开启 HyDE 时应把假设性原文送入向量检索；失败时回退原问题。"""
    service = make_vector_service(tmp_path, hyde=True)
    document = tmp_path / "report.md"
    document.write_text("星辰科技的核心供应商是晶源材料科技有限公司。", encoding="utf-8")
    service.sync_document(document, "改写.md")
    captured: dict[str, str] = {}

    def fake_hyde(question: str) -> str | None:
        return "假设性原文：晶源材料为星辰科技提供柔性显示模组。"

    def fake_embed(texts):
        captured["input"] = texts[0]
        return [[0.1] * 4]

    def fake_query(vector, knowledge_base_id="default", document_names=None, limit=None):
        return [{"id": "v1", "document_name": "改写.md", "path": "", "chunk_index": "0",
                 "text": "星辰科技的核心供应商是晶源材料科技有限公司。", "knowledge_base_id": "default"}]

    monkeypatch.setattr(service, "_hypothetical_answer", fake_hyde)
    monkeypatch.setattr(service, "_embed", fake_embed)
    monkeypatch.setattr(service, "_query_qdrant", fake_query)

    _, backend = service._retrieve("星辰科技的核心供应商是谁")

    assert captured["input"].startswith("假设性原文")
    assert "HyDE 改写" in backend

    monkeypatch.setattr(service, "_hypothetical_answer", lambda question: None)
    service._retrieve("星辰科技的核心供应商是谁")
    assert captured["input"] == "星辰科技的核心供应商是谁"
