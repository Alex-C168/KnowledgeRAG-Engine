# LangGraph 文档入库工作流

> 实现日期：2026-08-29 · 类型：主链路编排（项目定位「RAG + LangGraph」的 LangGraph 部分）

## 实现功能

- 文档入库主链路由 **LangGraph StateGraph** 编排：`extract_graph`（图谱抽取）→ `index_vectors`（向量索引）→ `summarize`（汇总），替代原先散落在 API 层的顺序调用。
- 三个 API 全部接入：文档上传、重新抽取、规则重载（批量重抽）。
- **节点产出可观测**：每个节点的真实产出写入 state 并汇聚为 `IngestionResult.trace`（如「图谱抽取：新增 2 实体、3 关系」「向量索引：1 个分块（local）」「工作流汇总：LangGraph 3 节点执行完成，状态 completed」），前端上传成功提示直接展示。
- **预留骨架**：状态机结构已就位，检查点（MemorySaver 断点续跑）和人工审核节点是明确的下一步，不需要重构即可加入。

## 实现思路 / 流程

1. `IngestionState`（TypedDict）：文档路径、展示名、知识库、抽取结果、分块数/后端、trace。
2. **节点复用现有服务**：`_extract_graph_node` 调 `FinancialGraphService.ingest_document`，`_index_vectors_node` 调 `DocumentRAGService.sync_document`——业务逻辑零重写，LangGraph 只做编排层。这是有意为之：先让状态机承载真实链路，再逐步加编排能力，避免「为了用框架而重写」。
3. `_build()`：`StateGraph(IngestionState)` + 三个 `add_node` + `add_edge(START→…→END)` + `compile()`。
4. `run()`：invoke 后把 state 中的 `rag_chunks` / `rag_backend` / `trace` 回填到 `IngestionResult`，API 响应结构不变（新增 trace 可选字段），前端向后兼容。
5. trace 传递：每个节点返回 `{"trace": [*state["trace"], 新消息]}`，节点间显式传递，避免 reducer 魔法带来的调试成本。

## 遇到的问题

- **真 bug：state 与结果对象脱节**：`_index_vectors_node` 把分块数写进了 state，但 `run()` 只回填了 trace——`rag_chunks_indexed` 恒为 0，而 trace 里明明显示「1 个分块」。测试断言 `rag_chunks_indexed >= 1` 当场抓住。修复：`run()` 统一回填 `rag_chunks_indexed` / `rag_backend` / `trace` 三项，并加断言防止回归。教训：**编排层引入的第二份状态必须与业务结果对象显式对齐**。
- **编译时机**：工作流依赖是 FastAPI per-request 构造，每次请求都会 `compile()`。当前 StateGraph 构建是微秒级纯对象操作，可接受；若后续加检查点/大图，应缓存编译产物（应用级单例）。
- **幂等性**：同名文档重复执行工作流必须替换旧抽取结果——依赖 `ingest_document` 既有的 remove-then-write 语义，测试验证两次执行后实体集合完全一致。

## 关键文件

- `backend/app/services/ingestion_workflow.py`：`IngestionState` / `DocumentIngestionWorkflow`
- `backend/app/api/v1.py`：`ingestion_workflow` 依赖 + upload / extract / reload-rules 三个端点
- `backend/app/models/financial.py`：`IngestionResult.trace`
- `frontend/src/App.vue` / `types/api.ts`：trace 展示
- 测试：`backend/tests/test_ingestion_workflow.py`（编排产出 + trace 三节点 + 幂等重跑）
