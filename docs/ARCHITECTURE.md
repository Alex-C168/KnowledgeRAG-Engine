# KnowledgeRAG Engine 技术架构

## 1. 架构目标

系统将非结构化文档转换为两类可验证知识资产：

1. 文档分块，用于基础 RAG 检索和原文问答。
2. 实体、关系与证据，用于确定性知识图谱查询和多跳分析。

两条检索链路共用同一批规范化文档，但各自维护索引和返回格式。

## 2. 组件

| 层级 | 组件 | 当前职责 |
| --- | --- | --- |
| 前端 | Vue 3、Naive UI | 知识库、文档、问答（流式渲染）、知识分析、数据源、检索分析和设置 |
| 图可视化 | Cytoscape.js | 单一力导向网络视图：实体搜索定位、连接度节点缩放、邻域聚焦、全屏和节点详情 |
| API | FastAPI、Pydantic | 参数校验、服务编排、错误转换、响应模型和 SSE 流式端点 |
| 预处理 | Unstructured | 多格式解析与 Markdown 规范化 |
| 文档检索 | Ollama Embedding、Qdrant | 向量召回与知识库隔离 |
| 降级检索 | 本地持久化索引 | Qdrant 或 Embedding 不可用时执行词法检索 |
| 回答生成 | Ollama 或第三方 OpenAI 兼容 API | 仅根据召回片段生成答案（同步与流式两条等价链路） |
| 图谱 | 本地 JSON、可选 Neo4j | 实体、关系、证据和多跳子图（Neo4j 镜像后台化 + 失败冷却） |
| 自定义数据源 | JSON 持久化 | 用户自由添加的第三方 API / RSS，密钥只写不读，支持连通性测试 |
| 工作流 | LangGraph | 文档入库主链路（抽取 → 索引 → 汇总）由 StateGraph 编排 |

## 3. 运行链路

### 3.1 文档 RAG

```text
文档 -> 解析 -> Markdown -> 分块 -> Embedding -> Qdrant/词法召回
     -> 文档名约束 -> Top-K 证据 -> LLM 生成 -> 来源列表
```

生成提示明确要求只使用给定证据。没有足够证据时返回无法确定，不允许编造文件、实体或结论。

流式变体：`POST /rag/qa/stream` 以 SSE 逐 token 推送回答，最后以 `final` 事件下发完整权威结果（含引用校验与降级状态）；引用越界或模型失败时整体替换为抽取式答案，与同步版 `/rag/qa` 行为一致。命中测试 `POST /rag/retrieval-test` 只运行检索前半段，不调用生成模型。

### 3.2 知识图谱

```text
Markdown -> 实体识别 -> 别名归一 -> 关系映射 -> 证据绑定
         -> 本地 JSON/Neo4j -> 实体查询或多跳遍历 -> 子图与证据
```

当前图谱链路是确定性查询，不调用生成模型猜测不存在的关系。

## 4. 数据隔离与降级

- 每个文档和分块带有 `knowledge_base_id`，检索不得跨知识库召回。
- Qdrant 不可用时，文档分块仍写入本地持久化索引。
- Neo4j 不可用时，当前本地 JSON 图仓储继续提供查询。
- 第三方对话模型不可用时，用户可以切换回本地 Ollama。

## 5. 服务生命周期与 LangGraph 工作流编排

**服务单例**：有状态服务（图谱、RAG、文档、知识库、规则、检索统计、自定义数据源）由 `backend/app/api/v1.py` 的 `_shared_service` 以进程级单例提供——它们的锁、缓存和启动逻辑（如 Neo4j 镜像）必须跨请求复用；`FastAPI Depends` 工厂默认按请求新建，直接用会让锁失效、启动逻辑反复执行（曾因此导致全站接口被 Neo4j DNS 超时拖慢 30 秒以上，详见 [Neo4j 镜像文档](features/Neo4j镜像与Cypher遍历.md)）。

文档入库主链路已由 LangGraph StateGraph 编排：`DocumentIngestionWorkflow` 以 `extract_graph → index_vectors → summarize` 三个节点组织，每个节点的真实产出写入 `IngestionResult.trace`（仅记录后端日志，不再透出到用户提示）。检查点（断点续跑）与人工审核节点是预留的演进方向。页面中的「智能问答-图谱查询」仍是确定性图谱查询，不走 LangGraph。

## 6. 文档索引

- [项目定位与边界](项目定位与边界.md)：定位声明、已实现功能索引、未做边界
- 功能实现细节（`features/`）：[引用级可追溯](features/引用级可追溯.md) · [检索重排与查询改写](features/检索重排与查询改写.md) · [流式问答](features/流式问答.md) · [命中测试](features/命中测试.md) · [自定义数据源](features/自定义数据源.md) · [离线评测体系](features/离线评测体系.md) · [Neo4j 镜像与 Cypher 遍历](features/Neo4j镜像与Cypher遍历.md) · [LLM 结构化抽取](features/LLM结构化抽取.md) · [PageRank 图算法](features/PageRank图算法.md) · [LangGraph 入库工作流](features/LangGraph入库工作流.md)
