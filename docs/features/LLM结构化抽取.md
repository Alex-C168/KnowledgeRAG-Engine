# LLM 结构化抽取（正则作校验层）

> 实现日期：2026-08-29 · 类型：图谱抽取增强（默认关闭，可开关）

## 实现功能

- 在实体关系抽取管线的正则+词典结果之外，追加一条 **LLM JSON 输出抽取路径**，覆盖正则难处理的长距依赖与复杂句式（如「A 的控股股东 B 的实际控制人 C」这类跨指代表达）。
- **校验层防幻觉**：LLM 结果必须通过三道检查才能入图——关系类型白名单、**实体名称必须能在原文中找到依据**、权重裁剪到 0-100。
- 开关默认**关闭**（`LLM_EXTRACTION_ENABLED=false`），避免每次上传都产生模型调用成本；开启后模型不可用时静默回退纯正则，抽取永不失败。

## 实现思路 / 流程

1. `ingest_document` 汇总 `list(_extract_explicit_relations(text))` + `list(_llm_extract_relations(text, canonical_names))`，统一走 `_register_extracted_relation` 登记（按需创建端点实体、生成稳定 relation_id）。
2. `_llm_extract_relations`：
   - Prompt 给出已知规范实体全称清单（最多 40 个）+ 输出 JSON Schema + 「只抽原文明确陈述的关系」约束；
   - 解析响应中第一个 JSON 数组（容忍 markdown 围栏），单条容错；
   - 校验失败的条目直接丢弃，不降级、不猜测。
3. **与正则结果的自然去重**：relation_id 由 `(类型, 源实体, 目标实体, 文档)` 确定性生成，LLM 与正则抽到同一关系时自动合并，正则结果永远先行入图——这就是「正则作校验层」的落点：LLM 只补充增量，不覆盖确定性结果。
4. 抽取重构：把原内联的关系登记代码提取为 `_register_extracted_relation`，正则路径与 LLM 路径共享同一登记逻辑，保证行为一致。

## 设计取舍

- **为什么不默认开**：每次入图多一次 LLM 调用（成本 + 3-60 秒延迟）；正则+词典对本项目核心文档类型覆盖率已高。面试答法：管线骨架已就位、校验层已闭环，打开开关即可灰度——这是「能力就绪、成本可控」的取舍，不是没做。
- **为什么用 JSON 输出而不是 function calling**：目标模型面宽（本地 Ollama + 任意 OpenAI 兼容端点），JSON 约束 + 后置校验足够可靠。

## 遇到的问题

- **测试文本太短触发守卫**：`_llm_extract_relations` 有 `len(text) < 50` 的最小长度守卫，初版测试文档只有 30 来个字，LLM 路径静默返回空，断言 `EMPLOYED_BY` 关系不存在。修正：加长测试文档。
- **实体计数断言偏低**：断言 `entities_created >= 3`，实际 2——「星辰科技」已被提及边（mentions）路径先建过，LLM 关系登记时不再重复计数。修正断言为 `>= 2` 并确认计数语义（只统计显式关系路径新建的实体）。

## 关键文件

- `backend/app/services/financial_graph_service.py`：`_llm_extract_relations` / `_register_extracted_relation` / `ingest_document`
- `backend/app/core/config.py`：`llm_extraction_enabled`
- 测试：`backend/tests/test_llm_extraction_and_evaluation.py`（LLM 补充正则外关系 + 幻觉拦截、默认关闭不发起请求、网络失败回退正则）
