"""图算法与 Neo4j 仓储回归测试：确定性指标、镜像参数和 Cypher 安全校验。"""

from pathlib import Path

from backend.app.core.config import Settings
from backend.app.services.financial_graph_service import FinancialGraphService
from backend.app.services.graph_algorithms import page_rank, top_influencers
from backend.app.services.neo4j_graph_repository import Neo4jGraphRepository
from backend.app.models.financial import ManualFinancialRecord, PenetrationRequest, RelationType


def test_page_rank_is_deterministic_and_normalized() -> None:
    """PageRank 结果归一化且在相同输入下完全确定。"""
    node_ids = ["a", "b", "c"]
    edges = [("a", "b", 50), ("b", "c", 30), ("c", "a", 90)]

    first = page_rank(node_ids, edges)
    second = page_rank(node_ids, edges)

    assert abs(sum(first.values()) - 1.0) < 1e-6
    assert first == second
    leader = top_influencers(first, limit=1)
    assert leader[0][0] == max(first, key=first.get)
    assert leader[0][1] == round(max(first.values()), 4)


def test_page_rank_handles_dangling_nodes() -> None:
    """没有出边的孤立节点不应破坏归一化。"""
    ranks = page_rank(["a", "b", "orphan"], [("a", "b", 40)])

    assert abs(sum(ranks.values()) - 1.0) < 1e-6
    assert ranks["orphan"] > 0


def test_safe_relation_type_blocks_cypher_injection() -> None:
    """关系类型进入 Cypher 前必须被清洗为合法标识符。"""
    assert Neo4jGraphRepository.safe_relation_type("HOLDS_SHARE") == "HOLDS_SHARE"
    assert Neo4jGraphRepository.safe_relation_type("holds-share") == "HOLDS_SHARE"
    assert Neo4jGraphRepository.safe_relation_type("x } DETACH DELETE n //") == "X___DETACH_DELETE_N___"
    assert Neo4jGraphRepository.safe_relation_type("") == "RELATED_TO"


def test_node_and_edge_rows_serialize_properties() -> None:
    """镜像行把嵌套属性序列化为 JSON 字符串，便于 Neo4j 扁平存储。"""
    import json

    node = {
        "id": "company-x",
        "name": "X 公司",
        "type": "Company",
        "risk_level": "high",
        "tags": ["风险规则：担保"],
        "properties": {"debt_ratio": 85.0, "origin": "document-extraction"},
    }
    row = Neo4jGraphRepository._node_row(node)

    assert row["id"] == "company-x"
    assert json.loads(row["properties_json"])["debt_ratio"] == 85.0

    edge = {
        "id": "rel-1",
        "source": "company-x",
        "target": "company-y",
        "type": "SUPPLIES_TO",
        "label": "供应",
        "weight": 32.5,
        "confidence": 0.9,
        "source_doc_id": "document-1",
        "evidence": "向 X 供应",
    }
    edge_row = Neo4jGraphRepository._edge_row(edge)

    assert edge_row["relation_type"] == "SUPPLIES_TO"
    assert edge_row["weight"] == 32.5


class RecordingTransaction:
    """记录 Cypher 语句与参数的假事务，替代真实 Neo4j 驱动。"""

    def __init__(self) -> None:
        self.statements: list[tuple[str, dict | None]] = []

    def run(self, query: str, **parameters) -> None:
        self.statements.append((query, parameters or None))


def test_apply_graph_runs_delete_merge_and_grouped_edges() -> None:
    """镜像事务先清空，再 MERGE 节点，关系按类型分批且类型已清洗。"""
    tx = RecordingTransaction()
    node_rows = [
        Neo4jGraphRepository._node_row({"id": "a", "name": "A", "type": "Company", "risk_level": "normal", "tags": [], "properties": {}}),
        Neo4jGraphRepository._node_row({"id": "b", "name": "B", "type": "Company", "risk_level": "normal", "tags": [], "properties": {}}),
    ]
    edge_rows = [
        Neo4jGraphRepository._edge_row({"id": "r1", "source": "a", "target": "b", "type": "SUPPLIES_TO", "label": "供应", "weight": None, "confidence": 1.0, "source_doc_id": "d", "evidence": "e"}),
        Neo4jGraphRepository._edge_row({"id": "r2", "source": "b", "target": "a", "type": "HOLDS_SHARE", "label": "持股", "weight": 30, "confidence": 1.0, "source_doc_id": "d", "evidence": "e"}),
        Neo4jGraphRepository._edge_row({"id": "r3", "source": "a", "target": "b", "type": "supplies-to", "label": "供应", "weight": None, "confidence": 1.0, "source_doc_id": "d", "evidence": "e"}),
    ]

    Neo4jGraphRepository._apply_graph(tx, node_rows, edge_rows)

    assert tx.statements[0][0].startswith("MATCH (n:KnowledgeEntity) DETACH DELETE")
    merge_query = tx.statements[1][0]
    assert "MERGE (e:KnowledgeEntity {id: row.id})" in merge_query
    grouped_types = {statement[0].split("MERGE (s)-[r:")[1].split(" ")[0] for statement in tx.statements[2:]}
    assert grouped_types == {"SUPPLIES_TO", "HOLDS_SHARE"}


class StubNeo4jRepository:
    """把 Cypher 子图遍历替换为固定返回，验证服务层的集成行为。"""

    def __init__(self, nodes: list[dict], edges: list[dict], fail: bool = False) -> None:
        self.enabled = True
        self.last_sync_ok = False
        self.last_sync_error: str | None = None
        self._nodes = nodes
        self._edges = edges
        self._fail = fail
        self.calls: list[tuple[str, int, list[str]]] = []

    def fetch_subgraph(self, start_id: str, depth: int, relation_types: list[str]):
        if self._fail:
            raise ConnectionError("neo4j down")
        self.calls.append((start_id, depth, relation_types))
        return self._nodes, self._edges

    def sync_graph(self, nodes: list[dict], edges: list[dict]) -> int:
        if self._fail:
            raise ConnectionError("neo4j down")
        return len(nodes)


def make_service(tmp_path: Path) -> FinancialGraphService:
    return FinancialGraphService(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            upload_dir=tmp_path / "documents",
            neo4j_password="",
            qdrant_url="",
            llm_extraction_enabled=False,
        )
    )


def test_penetration_uses_neo4j_cypher_subgraph_when_available(tmp_path: Path) -> None:
    """Neo4j 可用且未限定文档范围时，多跳分析应走 Cypher 子图并标记遍历后端。"""
    service = make_service(tmp_path)
    service.add_manual_record(
        ManualFinancialRecord(
            entity_name="华辰科技",
            counterparty_name="智源电子",
            relation_type=RelationType.supplies_to,
            weight=60,
            source_title="公告",
            evidence="华辰科技向智源电子采购核心零件。",
        )
    )
    payload = service._read_store()
    service.neo4j = StubNeo4jRepository(payload["nodes"], payload["edges"])

    result = service.penetration(
        PenetrationRequest(entity_id="company-华辰科技", analysis_type="supply_chain", depth=3, threshold=0)
    )

    assert result.metrics["traversal_backend"] == "Neo4j Cypher"
    assert "Neo4j Cypher" in result.summary
    assert service.neo4j.calls[0][0] == "company-华辰科技"
    assert "pagerank_leader" in result.metrics


def test_penetration_falls_back_to_local_bfs_on_neo4j_failure(tmp_path: Path) -> None:
    """Neo4j 遍历异常时必须回落到本地 BFS，保证分析仍然可用。"""
    service = make_service(tmp_path)
    service.add_manual_record(
        ManualFinancialRecord(
            entity_name="华辰科技",
            counterparty_name="智源电子",
            relation_type=RelationType.supplies_to,
            weight=60,
            source_title="公告",
            evidence="华辰科技向智源电子采购核心零件。",
        )
    )
    service.neo4j = StubNeo4jRepository([], [], fail=True)

    result = service.penetration(
        PenetrationRequest(entity_id="company-华辰科技", analysis_type="supply_chain", depth=3, threshold=0)
    )

    assert result.metrics["traversal_backend"] == "本地 BFS"
    assert result.metrics["affected_entities"] >= 1


def test_mirror_failure_does_not_break_local_ingest(tmp_path: Path) -> None:
    """Neo4j 镜像失败只记录状态，本地 JSON 权威数据照常写入。"""
    service = make_service(tmp_path)
    document = tmp_path / "doc.md"
    document.write_text("甲辰公司向乙卯公司供应芯片。", encoding="utf-8")
    service.neo4j = StubNeo4jRepository([], [], fail=True)

    result = service.ingest_document(document, "doc.md")

    assert result.status == "completed"
    assert service.neo4j.last_sync_ok is False
    assert service.neo4j.last_sync_error
    graph = service.graph()
    assert graph.edges


def test_local_ingest_marks_neo4j_mirror_in_dashboard(tmp_path: Path) -> None:
    """镜像成功后 dashboard 的 graph_storage 应显示 Neo4j 镜像。"""
    service = make_service(tmp_path)
    assert service.neo4j.enabled is False

    summary = service.dashboard(0)
    assert summary.graph_storage == "Local JSON"

    service.neo4j = StubNeo4jRepository([], [])
    service.neo4j.last_sync_ok = True
    summary = service.dashboard(0)
    assert summary.graph_storage == "Neo4j 镜像"
