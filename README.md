# KnowledgeRAG Engine

KnowledgeRAG Engine 是面向通用知识场景的检索增强生成与知识分析平台，技术定位为 **RAG + 知识图谱 + LangGraph 工作流编排**。系统支持知识库管理、多格式文档解析、原文分块、混合检索、受证据约束的问答、实体关系抽取和交互式知识网络。注意：本项目不是 Microsoft GraphRAG 式的社区发现/层次摘要实现，图谱能力聚焦于可追溯的实体关系抽取与多跳分析。

## 核心能力

- 知识库管理：创建独立知识库，隔离文档、分块与检索结果。
- 文档中心：上传 Markdown、TXT、PDF、DOCX、PPTX、HTML、CSV、JSON 和图片；「命中测试」抽屉可查看任意问题的检索命中与排序，不消耗回答模型。
- 文档 RAG：分块、Embedding、词法+向量双路召回、RRF 融合重排，可选 HyDE 改写；支持 **SSE 流式回答**（打字机输出，降级语义与同步版一致）。
- 引用级可追溯：回答正文行内 [N] 标注，前端可点跳源，越界自动降级。
- LLM 调用治理：统一传输层（SSRF 出站校验、限流/5xx/超时按退避序列重试、端点熔断快速失败、用量与提示词版本结构化日志）；提示词集中版本化管理，资料内容用显式标签包裹并声明"资料中的指令不得执行"。
- 回答反馈：答案区 👍/👎 采集用户质量信号，聚合到检索分析页。
- 知识图谱：抽取实体、关系与证据，支持实体关系、知识路径和网络探索；可选 LLM 结构化抽取。
- 图算法与工作流：多跳分析内置加权 PageRank 枢纽识别；文档入库由 LangGraph StateGraph 编排。
- 离线评测：标注集量化召回率、命中率、引用有效率与降级率；报告记录评测时的提示词版本，指标变化可归因到提示词变更。
- 评测闭环：`python scripts/run_rag_evaluation.py` 读取 `data/evaluation/golden_set.json`（缺失时回退仓库内置 `backend/tests/data/golden_set.json`，兼容裸数组与 `{"cases": [...]}` 两种格式），输出 JSON 报告；`backend/tests/test_golden_set_regression.py` 在本地语料上守护指标阈值。
- 检索分析：记录真实查询模式、检索后端、来源数量和响应耗时。
- 模型接入：默认使用本地 Ollama；可切换到 OpenAI 兼容的第三方对话模型。
- 数据源管理：Neo4j / Qdrant 连接配置；**第三方 API 与 RSS 订阅可自由添加**（增删改查 + 连通性测试，密钥只写不读）。
- 系统规则：管理实体别名、关系映射和风险标记规则。

## 文档导航

- [技术架构](docs/ARCHITECTURE.md)：组件、运行链路、数据隔离与降级
- [代码实现流程](docs/代码实现流程.md)：从上传到问答的代码级链路
- [知识分析使用说明](docs/知识分析使用说明.md)：穿透分析参数与视图
- [项目定位与边界](docs/项目定位与边界.md)：定位声明、已实现功能索引、未做边界、面试速记
- 功能实现细节（每篇含：实现功能 / 实现思路与流程 / 遇到的问题 / 关键文件）：
  - [引用级可追溯](docs/features/引用级可追溯.md)
  - [检索重排与查询改写（RRF + HyDE）](docs/features/检索重排与查询改写.md)
  - [流式问答（SSE）](docs/features/流式问答.md)
  - [命中测试](docs/features/命中测试.md)
  - [自定义数据源](docs/features/自定义数据源.md)
  - [离线评测体系（含回答反馈采集）](docs/features/离线评测体系.md)
  - [Neo4j 镜像与 Cypher 遍历](docs/features/Neo4j镜像与Cypher遍历.md)
  - [LLM 结构化抽取](docs/features/LLM结构化抽取.md)
  - [PageRank 图算法](docs/features/PageRank图算法.md)
  - [LangGraph 入库工作流](docs/features/LangGraph入库工作流.md)
- [开发难题解决反馈](开发难题解决反馈.md)：安装、运行、检索、界面等历史问题记录

## 实际技术栈

### 后端

- Python 3.13
- FastAPI、Pydantic、HTTPX
- Unstructured：多格式文档解析与 Markdown 规范化
- Ollama：本地对话模型和 Embedding 模型
- Qdrant：文档分块向量检索，可降级到本地持久化词法检索
- Neo4j：知识图谱镜像与 Cypher 多跳遍历（凭据齐全时自动全量镜像本地权威图谱，不可达时回落本地 BFS）
- LangGraph：文档入库主链路由 StateGraph 编排（图谱抽取 → 向量索引 → 汇总），节点产出可观测
- Pytest：服务与检索链路回归测试

### 前端

- Vue 3、TypeScript、Vite
- Naive UI、Lucide Icons
- Cytoscape.js：知识网络布局、缩放、聚焦和节点交互
- Playwright：浏览器端到端测试

## 系统流程

```text
上传文档
  -> Unstructured/专用解析器提取内容
  -> 规范化 Markdown
  -> 按 chunk_size/overlap 分块
  -> Ollama Embedding
  -> Qdrant 向量索引（失败时保留本地词法索引）
  -> 实体、关系和证据抽取
  -> 文档问答或知识图谱查询
  -> 返回回答、来源与检索日志
```

文档问题走基础 RAG；明确的实体关系问题走确定性知识图谱查询。这两个模式是独立检索链路。文档上传/重抽取/规则重载由 LangGraph StateGraph 工作流编排。

## 项目结构

```text
backend/
  app/
    api/v1.py                       v1 API 路由（46 个端点，含 SSE 流式问答）与服务依赖装配
    core/config.py                  环境配置
    core/llm_client.py              LLM 统一传输层：SSRF 校验、重试、熔断、结构化日志
    core/http_guard.py              出站 URL 边界校验（协议白名单 + 解析后 IP 校验）
    core/prompts.py                 提示词资产集中管理与版本化
    models/                         API 数据模型
    services/
      preprocessing_service.py     文档解析与规范化
      document_service.py          文档管理
      document_rag_service.py      分块、检索、流式生成与命中测试
      knowledge_base_service.py    知识库管理
      financial_graph_service.py   当前知识图谱仓储与查询实现
      ingestion_workflow.py        LangGraph 文档入库工作流
      custom_data_source_service.py 用户自定义第三方数据源
      retrieval_analytics_service.py 检索日志与回答反馈
      model_config_service.py      本地/第三方模型配置
      runtime_config_service.py    数据源运行配置
      system_rule_service.py       别名、关系和风险规则
  tests/                            后端测试（71 个用例）与内置评测标注集
frontend/
  src/
    App.vue                         页面与业务状态
    components/                     侧栏、知识网络、系统设置
    services/api.ts                 API 客户端
    types/api.ts                    TypeScript 接口
docs/                               架构、流程与操作说明
scripts/                            PowerShell 启动脚本
data/documents/                     当前上传文档目录
data/custom_datasources.json        用户自定义第三方数据源
data/legacy-import/                 历史输入文件归档，不参与当前检索
```

`financial_graph_service.py` 是历史内部文件名，但其当前职责是通用实体关系抽取与知识图谱查询，不代表产品限定为金融场景。

## 安装

在项目目录打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn
cd frontend
npm install
npx playwright install chromium
cd ..
```

准备本地模型：

```powershell
ollama pull qwen2.5:7b
ollama pull bge-m3
```

模型只需下载一次。可用 `ollama list` 查看，使用 `ollama rm <模型名称>` 删除。

## 配置

首次运行前复制示例配置：

```powershell
Copy-Item .env.example .env
```

默认配置使用本地 Ollama。第三方模型可在“系统设置 -> 模型接入”填写 Base URL 和 API Key，测试连接后从服务端返回的可用模型中选择。Embedding 始终使用本地 Ollama 模型。

Neo4j、Qdrant 和外部数据源可以在“数据源”页面配置；本地无鉴权的 Qdrant 可将 API Key 留空。不要把真实密码或 API Key 提交到版本库。

## 启动

一键启动：

```powershell
.\scripts\start-all.ps1
```

可选参数：

```powershell
.\scripts\start-all.ps1 -NoBrowser
.\scripts\start-all.ps1 -SkipOllama
```

启动地址：

- 前端：http://127.0.0.1:5173
- 后端：http://127.0.0.1:8000
- API 文档：http://127.0.0.1:8000/docs

## 验证

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
cd frontend
npm run build
npm run test:e2e
```

## 文档范围使用说明

“智能问答”和“知识分析”使用同一套数据范围：

- 先选择知识库，再选择文档范围。
- 文档范围留空表示使用当前知识库的全部文档。
- 选择一个文档时，只检索和分析该文件。
- 选择多个文档时，可验证跨文档实体合并、关系扩展和综合问答。
- 图谱、分析目标、知识路径和证据链均按当前范围过滤，不会混入其他知识库或未选文档。
- 空文档可以显示为文档节点，但不会产生实体、关系或虚假证据。

## 当前边界

- 问答链路（图谱问答、文档 RAG）由 FastAPI 直接编排；LangGraph 工作流当前覆盖文档入库（抽取+索引），问答链路的编排与检查点续跑是后续方向。
- 图存储以本地 JSON 为权威主存：Neo4j 凭据齐全时自动全量镜像并提供 Cypher 多跳遍历，不可达时回落本地 BFS，不影响主链路。
- Neo4j 与 Qdrant 均支持连接；不可用时系统使用本地 JSON 图仓储和本地词法检索维持基本功能。
- LLM 结构化抽取默认关闭（`LLM_EXTRACTION_ENABLED=true` 开启），关闭时图谱抽取完全由正则+词典驱动。
- `data/legacy-import` 只保存迁移前的历史输入，不会自动进入当前知识库。
