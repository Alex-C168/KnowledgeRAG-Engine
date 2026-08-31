"""纯 Python 图算法：加权 PageRank 影响力计算，无额外依赖。

定位说明：本项目是 RAG + 知识图谱 + LangGraph 编排的知识引擎，
不实现 Microsoft GraphRAG 式的社区发现/层次摘要。PageRank 用于
在多跳分析中定位影响传导的关键枢纽；未来切到 Neo4j GDS 时仍可
作为无图库环境下的确定性兜底实现。
"""

from __future__ import annotations

from collections import deque


def build_undirected_adjacency(node_ids: list[str], edges: list[tuple[str, str, float]]) -> dict[str, list[tuple[str, float]]]:
    """把有向边展开为带权无向邻接表；weight<=0 时按 0.1 下限参与计算。"""
    adjacency: dict[str, list[tuple[str, float]]] = {node_id: [] for node_id in node_ids}
    for source, target, weight in edges:
        if source == target or source not in adjacency or target not in adjacency:
            continue
        score = max(float(weight), 0.1)
        adjacency[source].append((target, score))
        adjacency[target].append((source, score))
    return adjacency


def page_rank(
    node_ids: list[str],
    edges: list[tuple[str, str, float]],
    damping: float = 0.85,
    iterations: int = 50,
) -> dict[str, float]:
    """加权 PageRank：以关系权重（比例或置信度）衡量影响力传导强度。"""
    adjacency = build_undirected_adjacency(node_ids, edges)
    if not node_ids:
        return {}
    ranks = {node_id: 1.0 / len(node_ids) for node_id in node_ids}
    for _ in range(iterations):
        outgoing_total = {
            node_id: sum(weight for _, weight in neighbors)
            for node_id, neighbors in adjacency.items()
        }
        dangling_mass = sum(ranks[node_id] for node_id in node_ids if not outgoing_total[node_id])
        next_ranks: dict[str, float] = {}
        for node_id in node_ids:
            inbound = sum(
                ranks[neighbor] * weight / outgoing_total[neighbor]
                for neighbor, weight in adjacency[node_id]
                if outgoing_total[neighbor] > 0
            )
            next_ranks[node_id] = (1 - damping) / len(node_ids) + damping * (
                inbound + dangling_mass / len(node_ids)
            )
        ranks = next_ranks
    total = sum(ranks.values()) or 1.0
    return {node_id: rank / total for node_id, rank in ranks.items()}


def top_influencers(ranks: dict[str, float], limit: int = 3) -> list[tuple[str, float]]:
    """返回影响力最高的前 N 个节点，得分四舍五入到 4 位便于展示。"""
    return [
        (node_id, round(score, 4))
        for node_id, score in sorted(ranks.items(), key=lambda pair: pair[1], reverse=True)[:limit]
    ]


def shortest_hop_distance(adjacency: dict[str, list], start: str) -> dict[str, int]:
    """无权最短跳数，供派生分析指标复用。"""
    distances = {start: 0}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        for neighbor, _ in adjacency.get(current, []):
            if neighbor not in distances:
                distances[neighbor] = distances[current] + 1
                queue.append(neighbor)
    return distances
