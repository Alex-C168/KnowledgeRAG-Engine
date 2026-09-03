"""golden set 评测闭环回归：标注集格式兼容、内置兜底与本地语料指标门禁。"""

import json
from pathlib import Path

from backend.app.core.config import Settings
from backend.app.core.prompts import RAG_ANSWER_PROMPT_VERSION
from backend.app.services.evaluation_service import GoldenCase, RetrievalEvaluationService

CORPUS = (
    "# 回归语料一\n\n"
    "星辰科技股份有限公司的核心供应商为晶源材料科技有限公司，采购占比32.5%。\n\n"
    "晶源材料主营柔性显示模组，2025年出货量行业前三。\n\n"
    "# 回归语料二\n\n"
    "华龙控股集团有限公司的实际控制人是林建国，通过龙盛投资持股68%。\n\n"
    "华龙地产股份有限公司由华龙控股持股75%。"
)


def make_service(tmp_path: Path) -> RetrievalEvaluationService:
    """构造不依赖 Qdrant 与对话模型的评测服务：检索走本地词法，回答走抽取式降级。"""
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        upload_dir=tmp_path / "documents",
        qdrant_url="",
        llm_api_base="",
        rag_chunk_size=200,
        rag_chunk_overlap=40,
        llm_retry_delays="0",
        llm_breaker_threshold=0,
    )
    return RetrievalEvaluationService(settings)


def test_load_golden_set_accepts_template_and_bare_list(tmp_path: Path) -> None:
    """标注集同时兼容 {"cases": [...]} 模板结构与裸用例数组。"""
    service = make_service(tmp_path)
    template = tmp_path / "template.json"
    template.write_text(
        json.dumps(
            {
                "_说明": "模板",
                "cases": [{"question": "核心供应商是谁", "expected_keywords": ["晶源材料"]}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert len(service.load_golden_set(template)) == 1

    bare = tmp_path / "bare.json"
    bare.write_text(
        json.dumps([{"question": "实际控制人是谁", "expected_keywords": ["林建国"]}], ensure_ascii=False),
        encoding="utf-8",
    )
    assert len(service.load_golden_set(bare)) == 1


def test_default_golden_set_falls_back_to_bundled_file(tmp_path: Path) -> None:
    """data/evaluation/golden_set.json 缺失时（全新克隆）回退仓库内置标注集。"""
    service = make_service(tmp_path)

    cases = service.load_golden_set()

    assert len(cases) >= 10


def test_golden_set_metrics_meet_thresholds(tmp_path: Path) -> None:
    """本地语料上检索命中与引用有效性必须达到门禁；无模型环境全部降级且序号有效。"""
    service = make_service(tmp_path)
    document = tmp_path / "corpus.md"
    document.write_text(CORPUS, encoding="utf-8")
    service.rag_service.sync_document(document, "回归语料.md")

    cases = [
        GoldenCase(question="星辰科技的核心供应商是谁", expected_keywords=["晶源材料"]),
        GoldenCase(question="晶源材料主营什么产品", expected_keywords=["柔性显示模组"]),
        GoldenCase(question="华龙控股的实际控制人是谁", expected_keywords=["林建国"]),
        GoldenCase(question="华龙控股持有华龙地产多少股份", expected_keywords=["75%"]),
    ]
    report = service.run(cases)

    assert report.total_cases == 4
    assert report.hit_rate >= 0.75
    assert report.keyword_recall >= 0.75
    assert report.citation_validity == 1.0
    # llm_api_base 为空：全部走抽取式降级，降级答案自带有效 [N] 序号。
    assert report.degrade_rate == 1.0
    assert report.prompt_version == RAG_ANSWER_PROMPT_VERSION
