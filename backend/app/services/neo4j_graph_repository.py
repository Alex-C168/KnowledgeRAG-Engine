"""Neo4j 图仓储：把本地 JSON 权威图谱镜像到 Neo4j，并提供 Cypher 多跳遍历。

设计原则：本地 JSON 仍是权威存储与降级兜底；Neo4j 凭据齐全且可达时，
每次图谱写入后做一次全量镜像（MERGE 幂等），多跳分析改用 Cypher 遍历。
任何 Neo4j 异常只记录状态，不影响本地主链路。
"""

from __future__ import annotations

import json
import re
import threading

from neo4j import GraphDatabase

from backend.app.core.config import Settings


class Neo4jGraphRepository:
    """围绕 KnowledgeEntity 节点与业务关系边的镜像与查询能力。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.RLock()
        self._driver = None
        self.last_sync_ok = False
        self.last_sync_error: str | None = None
        self.last_synced_nodes = 0
        self.last_synced_edges = 0

    @property
    def enabled(self) -> bool:
        """凭据齐全且镜像开关打开时才尝试写入。"""
        return bool(
            self.settings.neo4j_mirror_enabled
            and self.settings.neo4j_uri
            and self.settings.neo4j_user
            and self.settings.neo4j_password
        )

    def _get_driver(self):
        with self._lock:
            if self._driver is None:
                self._driver = GraphDatabase.driver(
                    self.settings.neo4j_uri,
                    auth=(self.settings.neo4j_user, self.settings.neo4j_password),
                    connection_timeout=5,
                    max_connection_pool_size=10,
                )
            return self._driver

    def close(self) -> None:
        """关闭懒加载的驱动连接池。"""
        with self._lock:
            if self._driver is not None:
                self._driver.close()
                self._driver = None

    def sync_graph(self, nodes: list[dict], edges: list[dict]) -> int:
        """全量镜像：清空实体标签后按 JSON 权威数据重写，保证双侧一致。"""
        node_rows = [self._node_row(item) for item in nodes]
        edge_rows = [self._edge_row(item) for item in edges]
        with self._get_driver().session() as session:
            session.execute_write(self._apply_graph, node_rows, edge_rows)
        self.last_sync_ok = True
        self.last_sync_error = None
        self.last_synced_nodes = len(node_rows)
        self.last_synced_edges = len(edge_rows)
        return len(node_rows)

    def fetch_subgraph(
        self,
        start_id: str,
        depth: int,
        relation_types: list[str],
    ) -> tuple[list[dict], list[dict]]:
        """用 Cypher 变长路径从起点拉取限深子图，返回与本地 JSON 同构的节点和边。"""
        safe_depth = max(1, min(int(depth), 10))
        safe_types = sorted({self.safe_relation_type(value) for value in relation_types})
        pattern = f":{'|'.join(safe_types)}" if safe_types else ""
        query = (
            f"MATCH path = (start:KnowledgeEntity {{id: $start_id}})-[{pattern}*1..{safe_depth}]-(other) "
            "RETURN path LIMIT 500"
        )
        nodes: dict[str, dict] = {}
        edges: dict[str, dict] = {}
        with self._get_driver().session() as session:
            for record in session.run(query, start_id=start_id):
                path = record["path"]
                for node in path.nodes:
                    nodes[node["id"]] = self._node_from_entity(node)
                for relation in path.relationships:
                    edge = self._edge_from_relation(relation)
                    edges[edge["id"]] = edge
        return list(nodes.values()), list(edges.values())

    def statistics(self) -> dict[str, int]:
        """读取 Neo4j 内的实体和关系数量，用于状态核对。"""
        with self._get_driver().session() as session:
            node_count = session.run("MATCH (n:KnowledgeEntity) RETURN count(n) AS total").single()["total"]
            edge_count = session.run(
                "MATCH (:KnowledgeEntity)-[r]->(:KnowledgeEntity) RETURN count(r) AS total"
            ).single()["total"]
        return {"nodes": node_count, "edges": edge_count}

    @staticmethod
    def safe_relation_type(value: str) -> str:
        """关系类型不能参数化，只允许大写字母、数字和下划线进入 Cypher。"""
        cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(value)).upper()
        return cleaned or "RELATED_TO"

    @staticmethod
    def _node_row(node: dict) -> dict:
        """把本地 JSON 节点转成 MERGE 参数；嵌套属性序列化为 JSON 字符串。"""
        return {
            "id": str(node["id"]),
            "name": str(node.get("name") or ""),
            "type": str(node.get("type") or ""),
            "risk_level": str(node.get("risk_level") or "normal"),
            "tags": [str(tag) for tag in (node.get("tags") or [])],
            "properties_json": json.dumps(node.get("properties") or {}, ensure_ascii=False),
        }

    @staticmethod
    def _edge_row(edge: dict) -> dict:
        """把本地 JSON 关系转成按类型分组的 MERGE 参数。"""
        return {
            "edge_id": str(edge["id"]),
            "source": str(edge["source"]),
            "target": str(edge["target"]),
            "relation_type": Neo4jGraphRepository.safe_relation_type(edge.get("type") or "RELATED_TO"),
            "label": str(edge.get("label") or ""),
            "weight": edge.get("weight"),
            "confidence": float(edge.get("confidence") or 1.0),
            "source_doc_id": str(edge.get("source_doc_id") or ""),
            "evidence": str(edge.get("evidence") or ""),
        }

    @staticmethod
    def _apply_graph(tx, node_rows: list[dict], edge_rows: list[dict]) -> None:
        """单个事务内完成清空、节点 MERGE 与按类型分批的关系 MERGE。"""
        tx.run("MATCH (n:KnowledgeEntity) DETACH DELETE n")
        tx.run(
            """
            UNWIND $rows AS row
            MERGE (e:KnowledgeEntity {id: row.id})
            SET e.name = row.name,
                e.type = row.type,
                e.risk_level = row.risk_level,
                e.tags = row.tags,
                e.properties_json = row.properties_json
            """,
            rows=node_rows,
        )
        grouped: dict[str, list[dict]] = {}
        for row in edge_rows:
            grouped.setdefault(row["relation_type"], []).append(row)
        for relation_type, rows in grouped.items():
            tx.run(
                f"""
                UNWIND $rows AS row
                MATCH (s:KnowledgeEntity {{id: row.source}})
                MATCH (t:KnowledgeEntity {{id: row.target}})
                MERGE (s)-[r:{relation_type} {{edge_id: row.edge_id}}]->(t)
                SET r.label = row.label,
                    r.weight = row.weight,
                    r.confidence = row.confidence,
                    r.source_doc_id = row.source_doc_id,
                    r.evidence = row.evidence
                """,
                rows=rows,
            )

    def _node_from_entity(self, node) -> dict:
        """把 Neo4j 节点还原为与本地 JSON 相同结构的 dict。"""
        try:
            properties = json.loads(node.get("properties_json") or "{}")
        except (TypeError, ValueError):
            properties = {}
        return {
            "id": node["id"],
            "name": node.get("name") or "",
            "type": node.get("type") or "Company",
            "risk_level": node.get("risk_level") or "normal",
            "tags": list(node.get("tags") or []),
            "properties": properties,
        }

    def _edge_from_relation(self, relation) -> dict:
        """把 Neo4j 关系还原为与本地 JSON 相同结构的 dict。"""
        return {
            "id": relation.get("edge_id") or "",
            "source": relation.start_node["id"],
            "target": relation.end_node["id"],
            "type": relation.type,
            "label": relation.get("label") or "",
            "weight": relation.get("weight"),
            "confidence": float(relation.get("confidence") or 1.0),
            "source_doc_id": relation.get("source_doc_id") or "",
            "evidence": relation.get("evidence") or "",
        }
