from pathlib import Path

from backend.app.core.config import Settings
from backend.app.models.financial import ManualFinancialRecord, PenetrationRequest, RelationType
from backend.app.services.financial_graph_service import FinancialGraphService


def make_service(tmp_path: Path) -> FinancialGraphService:
    return FinancialGraphService(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            upload_dir=tmp_path / "documents",
            neo4j_password="",
            qdrant_url="",
        )
    )


def test_manual_evidence_supports_supply_chain_penetration(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    service.add_manual_record(
        ManualFinancialRecord(
            entity_name="华辰科技",
            counterparty_name="智源电子",
            relation_type=RelationType.supplies_to,
            relation_label="依赖供应商",
            weight=62,
            source_title="供应商公告",
            evidence="公告显示华辰科技对智源电子的核心零件采购依赖度为 62%。",
        )
    )
    service.add_manual_record(
        ManualFinancialRecord(
            entity_name="智源电子",
            counterparty_name="海岳材料",
            relation_type=RelationType.supplies_to,
            weight=46,
            source_title="采购报告",
            evidence="采购报告显示智源电子向海岳材料采购关键材料。",
        )
    )
    result = service.penetration(
        PenetrationRequest(
            entity_id="company-华辰科技",
            analysis_type="supply_chain",
            depth=3,
            threshold=0,
            shock_simulation=True,
        )
    )

    names = {node.name for node in result.graph.nodes}
    assert {"华辰科技", "智源电子", "海岳材料"}.issubset(names)
    assert result.metrics["affected_entities"] >= 2
    assert result.evidence


def test_document_ingestion_keeps_evidence(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    document = tmp_path / "announcement.md"
    document.write_text("星云公司持有远海公司 30% 股权。星云公司向华光公司供应核心零件。", encoding="utf-8")

    result = service.ingest_document(document, "公告.md")
    graph = service.graph()

    assert result.entities_created >= 3
    assert any(edge.type.value == "HOLDS_SHARE" and edge.weight == 30 for edge in graph.edges)
    assert any("30% 股权" in edge.evidence for edge in graph.edges)


def test_graph_is_isolated_by_knowledge_base(tmp_path: Path) -> None:
    """文档问答下方图谱只能包含当前知识库文档贡献的实体与关系。"""
    service = make_service(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    first.write_text(
        "甲方科技有限公司向乙方材料有限公司供应核心零件。",
        encoding="utf-8",
    )
    second.write_text(
        "丙方软件有限公司向丁方数据有限公司供应平台服务。",
        encoding="utf-8",
    )

    service.ingest_document(first, "甲知识.md", "knowledge-a")
    service.ingest_document(second, "乙知识.md", "knowledge-b")

    first_graph = service.graph("knowledge-a")
    second_graph = service.graph("knowledge-b")
    first_names = {node.name for node in first_graph.nodes}
    second_names = {node.name for node in second_graph.nodes}

    assert {"甲知识.md", "甲方科技有限公司", "乙方材料有限公司"}.issubset(first_names)
    assert "丙方软件有限公司" not in first_names
    assert {"乙知识.md", "丙方软件有限公司", "丁方数据有限公司"}.issubset(second_names)
    assert "甲方科技有限公司" not in second_names
    assert first_graph.edges
    assert second_graph.edges
    assert all(edge.source_doc_id in {node.id for node in first_graph.nodes if node.name == "甲知识.md"} for edge in first_graph.edges)
    assert all(edge.source_doc_id in {node.id for node in second_graph.nodes if node.name == "乙知识.md"} for edge in second_graph.edges)


def test_graph_and_analysis_are_limited_to_selected_documents(tmp_path: Path) -> None:
    """同知识库多文档场景下，图谱和多跳分析只读取用户选中的文件。"""
    service = make_service(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    first.write_text("甲方科技有限公司向乙方材料有限公司供应核心零件。", encoding="utf-8")
    second.write_text("甲方科技有限公司向丙方软件有限公司供应平台服务。", encoding="utf-8")
    service.ingest_document(first, "01.md", "knowledge-a")
    service.ingest_document(second, "02.md", "knowledge-a")

    selected = service.graph("knowledge-a", ["02.md"])
    analysis = service.penetration(PenetrationRequest(
        entity_id="company-甲方科技有限公司",
        analysis_type="entity_relationship",
        knowledge_base_id="knowledge-a",
        document_names=["02.md"],
    ))

    assert "02.md" in {node.name for node in selected.nodes}
    assert "01.md" not in {node.name for node in selected.nodes}
    assert "丙方软件有限公司" in {node.name for node in analysis.graph.nodes}
    assert "乙方材料有限公司" not in {node.name for node in analysis.graph.nodes}


def test_reingestion_prefers_full_names_and_removes_stale_aliases(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    document = tmp_path / "research.md"
    document.write_text(
        """# 瑞达新材料股份有限公司研究报告

- **瑞达控股集团有限公司**：控股股东。
- **瑞达光伏材料（越南）有限公司**：境外子公司。
- **个人风险向上市公司**：风险传导说明。

> - (瑞达控股集团)--[:HOLDS_SHARE{ratio:42.3%}]-->(瑞达新材)
> - (赵刚)--[:PERSONAL_GUARANTEE_FOR{amount:1亿元}]-->(瑞达控股集团)
> - (瑞达新材)--[:HOLDS_SHARE{ratio:80%}]-->(瑞达光伏材料(越南))
""",
        encoding="utf-8",
    )

    service.ingest_document(document, "瑞达研究.md")
    service.ingest_document(document, "瑞达研究.md")
    graph = service.graph()
    names = {node.name for node in graph.nodes}

    assert "瑞达控股集团有限公司" in names
    assert "瑞达控股集团" not in names
    assert "瑞达光伏材料（越南）有限公司" in names
    assert "瑞达光伏材料(越南)" not in names
    assert "个人风险向上市公司" not in names
    assert sum(edge.type == RelationType.guarantee_for for edge in graph.edges) == 1


def test_financial_report_annotations_and_supplier_table_support_penetration(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    document = tmp_path / "research.md"
    document.write_text(
        """# 星辰科技深度研究报告

星辰科技股份有限公司（简称“星辰科技”）是一家智能穿戴企业。

## 前五大供应商

| 排名 | 供应商名称 | 采购内容 | 采购金额占比 | 是否关联方 |
| --- | --- | --- | --- | --- |
| 1 | **晶源材料科技有限公司** | 柔性显示模组 | **32.5%** | 否 |
| 2 | 宏芯微电子股份有限公司 | 处理器芯片 | 10.2% | 否 |

> - (晶源材料)--[:SUPPLIES_TO{product:“柔性显示模组”, ratio:32.5%}]-->(星辰科技)
> - (龙腾电子)--[:CUSTOMER_OF{ratio:25%}]-->(星辰科技)
""",
        encoding="utf-8",
    )

    result = service.ingest_document(document, "星辰科技研报.md")
    graph = service.graph()
    root_id = "company-星辰科技股份有限公司"
    penetration = service.penetration(
        PenetrationRequest(
            entity_id=root_id,
            analysis_type="supply_chain",
            depth=3,
            threshold=0,
        )
    )

    names = {node.name for node in penetration.graph.nodes}
    supply_edges = [edge for edge in graph.edges if edge.type == RelationType.supplies_to]
    assert result.relations_created >= 5
    assert {"星辰科技股份有限公司", "晶源材料科技有限公司", "宏芯微电子股份有限公司", "龙腾电子"}.issubset(names)
    assert any(edge.weight == 32.5 for edge in supply_edges)
    assert all(edge.target == root_id for edge in graph.edges if edge.type in {RelationType.supplies_to, RelationType.customer_of})
    assert all("向子公司" not in node.name for node in graph.nodes)
    assert penetration.metrics["affected_entities"] >= 3
    assert penetration.evidence


def test_company_name_keyword_query_returns_existing_companies(tmp_path: Path) -> None:
    service = make_service(tmp_path)
    service.add_manual_record(
        ManualFinancialRecord(
            entity_name="常州瑞达置业有限公司",
            counterparty_name="常州瑞丰投资管理合伙企业",
            relation_type=RelationType.holds_share,
            weight=35,
            source_title="常州企业公告",
            evidence="常州瑞丰投资管理合伙企业持有常州瑞达置业有限公司 35% 股权。",
        )
    )
    service.add_manual_record(
        ManualFinancialRecord(
            entity_name="星辰科技股份有限公司",
            counterparty_name="深圳联达包装有限公司",
            relation_type=RelationType.supplies_to,
            source_title="供应链公告",
            evidence="深圳联达包装有限公司向星辰科技股份有限公司供应包装材料。",
        )
    )

    result = service.answer("公司名称中带常州的有哪些公司")

    assert result.unresolved_entity is None
    assert "共有 2 家" in result.answer
    assert "常州瑞达置业有限公司" in result.answer
    assert "常州瑞丰投资管理合伙企业" in result.answer
    assert "星辰科技股份有限公司" not in result.answer
    assert {node.name for node in result.graph.nodes} == {
        "常州瑞达置业有限公司", "常州瑞丰投资管理合伙企业"
    }
    assert result.graph.edges == []
    assert result.evidence


def test_markdown_alias_tables_and_generic_relationship_query(tmp_path: Path) -> None:
    """通用关系问法应同时返回股权、供应和担保，且无序表格不能漏掉供应商。"""
    service = make_service(tmp_path)
    document = tmp_path / "knowledge.md"
    document.write_text(
        """# 供应链关系

- **星辰科技股份有限公司**（简称：星辰科技）是设备制造商。
- **星辉半导体有限公司**（简称：星辉半导体）是星辰科技的核心供应商。
- 星辰科技持有星辉半导体 **12.5%** 的股份。
- 星辰科技为星辉半导体的贷款提供连带责任担保。

| 星辰科技主要供应商 | 供应品类 | 占比 |
| --- | --- | --- |
| 星辉半导体 | 芯片 | 32% |
| 京东方光电 | 显示模组 | 24% |
""",
        encoding="utf-8",
    )

    service.ingest_document(document, "测试文档.md")
    graph = service.graph()
    result = service.answer("星辰科技与星辉半导体之间有哪些关系？")
    edge_types = {edge.type for edge in result.graph.edges}

    assert RelationType.holds_share in edge_types
    assert RelationType.supplies_to in edge_types
    assert RelationType.guarantee_for in edge_types
    assert "京东方光电" in {node.name for node in graph.nodes}
    assert all(node.name != "持有公司" for node in graph.nodes)
