from pathlib import Path

from backend.app.core.config import Settings
from backend.app.models.financial import (
    EntityAliasRuleInput,
    RelationMappingRuleInput,
    RelationType,
    RiskRuleInput,
)
from backend.app.services.financial_graph_service import FinancialGraphService
from backend.app.services.system_rule_service import SystemRuleService


def make_services(tmp_path: Path) -> tuple[FinancialGraphService, SystemRuleService]:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        upload_dir=tmp_path / "documents",
        neo4j_password="",
        qdrant_url="",
    )
    return FinancialGraphService(settings), SystemRuleService(settings.data_dir)


def test_entity_alias_merges_existing_nodes_and_supports_query(tmp_path: Path) -> None:
    graph_service, rules = make_services(tmp_path)
    document = tmp_path / "aliases.md"
    document.write_text(
        "# 星辰科技股份有限公司\n\n> - (星辰科技股份有限公司)--[:HOLDS_SHARE{ratio:100%}]-->(StarGlobe Inc.)\n",
        encoding="utf-8",
    )
    graph_service.ingest_document(document, "别名测试.md")
    rules.add_alias(EntityAliasRuleInput(
        canonical_name="星辰健康科技（东莞）有限公司",
        aliases=["StarGlobe Inc."],
    ))
    graph_service.reapply_configured_rules()

    names = {node.name for node in graph_service.graph().nodes}
    assert "StarGlobe Inc." not in names
    assert "星辰健康科技（东莞）有限公司" in names
    assert "星辰健康科技（东莞）有限公司" in graph_service.answer("StarGlobe Inc.的股东是谁").answer


def test_custom_relation_mapping_is_used_during_ingestion(tmp_path: Path) -> None:
    graph_service, rules = make_services(tmp_path)
    rules.add_relation(RelationMappingRuleInput(
        phrase="战略供货给",
        relation_type=RelationType.supplies_to,
        label="战略供货",
    ))
    document = tmp_path / "mapping.md"
    document.write_text("晶源材料科技有限公司战略供货给星辰科技股份有限公司。", encoding="utf-8")
    graph_service.ingest_document(document, "关系映射.md")

    edges = [edge for edge in graph_service.graph().edges if edge.type == RelationType.supplies_to]
    assert len(edges) == 1
    assert edges[0].label == "战略供货"


def test_risk_rule_promotes_and_restores_entity_risk(tmp_path: Path) -> None:
    graph_service, rules = make_services(tmp_path)
    document = tmp_path / "risk.md"
    document.write_text("星辰科技股份有限公司持有远航物流有限公司 70%股权。", encoding="utf-8")
    graph_service.ingest_document(document, "风险规则.md")
    rule = rules.add_risk(RiskRuleInput(
        name="高比例股权风险",
        relation_type=RelationType.holds_share,
        metric="weight",
        operator="gte",
        threshold=50,
        risk_level="high",
    ))
    graph_service.reapply_configured_rules()
    companies = [node for node in graph_service.graph().nodes if node.type.value == "Company"]
    assert companies and all(node.risk_level == "high" for node in companies)
    assert all("风险规则：高比例股权风险" in node.tags for node in companies)

    rules.delete_risk(rule.id)
    graph_service.reapply_configured_rules()
    companies = [node for node in graph_service.graph().nodes if node.type.value == "Company"]
    assert all(node.risk_level == "normal" for node in companies)
    assert all(not node.tags for node in companies)
