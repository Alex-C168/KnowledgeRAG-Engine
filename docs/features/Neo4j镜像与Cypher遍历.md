# Neo4j 镜像写入与 Cypher 多跳遍历

> 实现日期：2026-08-29 · 类型：图存储真实接入（把最大「预留」变「已做」）

## 实现功能

- **写路径镜像**：本地 JSON 仍是权威主存；Neo4j 凭据齐全时（`NEO4J_MIRROR_ENABLED=true` 且 URI/用户/密码完整），每次图谱写入（入图、删除、规则重算）后自动**全量镜像**到 Neo4j。
- **读路径加速**：多跳分析（知识穿透）在未限定知识库/文档范围时，改用 **Cypher 变长路径**从起点拉取限深子图；`traversal_backend` 指标明确区分「Neo4j Cypher / 本地 BFS」，Neo4j 异常自动回落本地遍历，分析永不中断。
- **状态可观测**：dashboard 的 `graph_storage` 随镜像状态显示「Neo4j 镜像 / Local JSON」；仓储记录 `last_sync_ok` / `last_sync_error` / 同步节点数。
- 事务内仅操作 `KnowledgeEntity` 标签的节点，不影响 Neo4j 库中其他数据。

## 实现思路 / 流程

1. `Neo4jGraphRepository`（同步驱动，懒加载连接池）：
   - `sync_graph`：单事务内 `MATCH (n:KnowledgeEntity) DETACH DELETE n` → `UNWIND $rows MERGE` 节点 → 关系**按类型分批** `MERGE (s)-[r:TYPE {edge_id}]->(t)`（`edge_id` 保证幂等）。全量镜像而非增量，彻底避免双侧漂移。
   - `fetch_subgraph`：`MATCH path=(start {id:$id})-[TYPES*1..depth]-(other) RETURN path LIMIT 500`，把 Neo4j 节点/关系还原成与本地 JSON **同构**的 dict，服务层零改动复用实体/关系模型。
2. **Cypher 注入防御**：Neo4j 不能参数化关系类型，`safe_relation_type` 用 `[^A-Za-z0-9_]` 白名单清洗后才允许进入 Cypher 文本。
3. **一致性边界**：本地 JSON 与 Neo4j 是「权威 + 镜像」而非双主——所有业务查询的过滤逻辑（知识库归属、文档范围）仍以 JSON 侧为准；Neo4j 只在**全图范围**的多跳分析时提供遍历加速，从根上回避了双写不一致的判断难题。
4. **失败容忍**：`_mirror_to_neo4j` 捕获一切异常只记录状态；Neo4j 宕机时上传/删除照常完成。
5. **后台化与失败冷却**（2026-08-30 增补）：启动镜像放在 daemon 线程执行，构造函数不再被 DNS 超时拖住；镜像失败后进入 **5 分钟冷却期**，冷却期内跳过重试——否则「对不可达主机的每次写入都要等一次完整 DNS 超时」会把上传/删除链路拖慢数十秒。

## 遇到的问题

- **每请求重建服务导致镜像阻塞全站**（2026-08-30 修复）：依赖提供函数曾按请求 `new FinancialGraphService(...)`，而构造函数会同步执行 Neo4j 镜像——远程 Aura 域名 DNS 解析失败时单次要 30 秒以上，导致 dashboard/graph/datasources 等所有依赖它的接口全部卡顿（实测 30~60 秒）。修复：`backend/app/api/v1.py` 的有状态服务全部改为进程级单例（`_shared_service`，线程安全），镜像改为后台线程 + 失败冷却。修复后接口耗时 0.005~0.04 秒。教训：**带锁和启动逻辑的有状态服务必须跨请求复用，FastAPI 的 `Depends` 工厂函数默认行为恰恰相反。**

- **用户环境已有真实 Neo4j Aura 实例**：镜像功能合入后，下次启动后端就会真实写入该库（首次会清空 `KnowledgeEntity` 标签节点后重写）。已在 README/边界文档明示，并给出 `NEO4J_MIRROR_ENABLED=false` 的关闭开关——**对已部署环境引入自动写入行为时，必须同时给出关闭手段**。
- **测试用例「甲公司」抽取不出关系**：排查半天不是回归——实体抽取正则要求公司后缀前至少 2 个字符（`{2,32}(?:集团|公司|银行)`），「甲公司」只有 1 个字。修正测试数据为「甲辰公司」。教训：新测试先验证基线行为，再怀疑代码。
- **目录重命名被占用**：把项目根目录 `GraphRAG-Knowledge-Engine` 改名时遇到 `Device or resource busy`，ZCode 会话工作区锚定在该目录。结论：会话内无法自改锚点，留作手动步骤（`ren` 命令在任意 cmd 位置执行，关键是关闭占用进程）。

## 关键文件

- `backend/app/services/neo4j_graph_repository.py`：镜像与 Cypher 查询
- `backend/app/services/financial_graph_service.py`：`_write_store` 镜像钩子 / `_neo4j_penetration_graph` / dashboard 状态
- `backend/app/core/config.py`：`neo4j_mirror_enabled`
- 测试：`backend/tests/test_graph_algorithms_and_neo4j.py`（Cypher 注入防御、镜像事务语句、回落 BFS、镜像失败不阻塞入图）
