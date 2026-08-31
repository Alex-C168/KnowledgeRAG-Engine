# 加权 PageRank 关键枢纽识别

> 实现日期：2026-08-29 · 类型：图分析增强
> 定位说明：**社区发现（标签传播）曾随本项一起试做，后按项目定位主动废弃**——社区发现/层次摘要是 Microsoft GraphRAG 的标志性路线，与本项目「RAG + 知识图谱 + LangGraph」定位不符。本项目不是 GraphRAG 实现。

## 实现功能

- 多跳穿透分析（知识分析页）内置**加权 PageRank**：在本次分析命中的子图上计算节点影响力，输出 `pagerank_leader`（关键枢纽实体名）指标，并把「关键枢纽为 X（PageRank 0.4038）」写入分析摘要。
- 纯 Python 实现，无 networkx/GDS 依赖，结果**确定性**（相同输入逐位一致）；未来切 Neo4j GDS 后此实现保留为无图库环境的兜底。

## 实现思路 / 流程

1. 子图准备：取穿透结果子图中非 Document 类型节点；边权取关系 `weight`（持股/供应比例），无权重时取 `confidence`——影响力沿业务权重传导。
2. `build_undirected_adjacency`：有向边展开为带权无向邻接表（穿透分析本就双向遍历），权重下限 0.1，避免零权边在迭代中丢失节点。
3. `page_rank`：标准幂迭代 50 轮，damping=0.85；**dangling 节点质量再分配**（无出边节点的 rank 均摊给全图），最终按总和归一化——保证输出是合法概率分布。
4. `top_influencers(ranks, 1)` 取第一名，回填指标与摘要；子图只有根节点时无 leader 输出。

## 设计取舍

- **为什么在子图上算而不是全图**：用户要的是「这次分析里谁最关键」，全图 PageRank 的全局排名对局部穿透问题噪音太大；子图规模小（≤ 限深 BFS 触达范围），幂迭代毫秒级完成。
- **为什么废弃社区发现**：见顶部定位说明。面试答法：「我试做过标签传播，评估后移除——社区发现是 GraphRAG 摘要式路线的起点，与本项目证据链优先的设计不匹配；保留的是与证据链互补的枢纽识别。」

## 遇到的问题

- **断言与四舍五入打架**：`top_influencers` 返回值 round 到 4 位，测试却拿它与未取整的 `max(values)` 减 1e-9 比较，恒失败。修正为与 `round(max, 4)` 对齐——数值型 API 的测试要么全程未取整，要么全程取整，不要混比。
- **dangling 节点破坏归一化**：孤立节点（无任何边）第一版让 `sum(ranks) != 1`，补上 dangling mass 均摊后修复，并加了专门的归一化测试。

## 关键文件

- `backend/app/services/graph_algorithms.py`：`page_rank` / `top_influencers` / `build_undirected_adjacency` / `shortest_hop_distance`
- `backend/app/services/financial_graph_service.py`：`penetration` 第四步指标计算
- `frontend/src/App.vue`：`metricLabel`（关键枢纽 / 遍历后端翻译）
- 测试：`backend/tests/test_graph_algorithms_and_neo4j.py`（确定性 + 归一化、dangling 节点）
