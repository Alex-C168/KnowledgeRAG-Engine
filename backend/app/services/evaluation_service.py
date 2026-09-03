"""离线评测服务：用标注集量化文档 RAG 的检索召回、引用有效性与降级率。

评测闭环回答「你怎么证明 RAG 变好了」：对每个标注用例执行真实 answer() 流程，
统计关键词召回率、来源命中率、行内引用有效率与抽取式降级率，输出可存档的 JSON 报告。
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from pydantic import BaseModel, Field

from backend.app.core.config import Settings
from backend.app.core.prompts import RAG_ANSWER_PROMPT_VERSION
from backend.app.models.financial import DocumentRAGResponse
from backend.app.services.document_rag_service import DocumentRAGService

logger = logging.getLogger(__name__)

# 仓库内置标注集：随版本库分发；data/evaluation/golden_set.json 不存在时（如全新克隆）兜底。
DEFAULT_GOLDEN_SET_PATH = Path(__file__).resolve().parents[2] / "tests" / "data" / "golden_set.json"


class GoldenCase(BaseModel):
    """一条标注评测用例：问题、检索范围和期望命中的关键词。"""

    question: str
    knowledge_base_id: str = "default"
    document_names: list[str] = Field(default_factory=list)
    # 期望答案/证据片段中至少出现的关键词，对应标注的相关分块内容。
    expected_keywords: list[str] = Field(min_length=1)


class EvaluationCaseResult(BaseModel):
    """单个用例的评测明细。"""

    question: str
    keyword_recall: float
    matched_keywords: list[str]
    missing_keywords: list[str]
    full_hit: bool
    citations_used: int
    citations_valid: bool | None
    degraded: bool
    duration_ms: int
    generation_backend: str


class EvaluationReport(BaseModel):
    """一次评测聚合结果，可直接写为 JSON 存档。"""

    total_cases: int
    keyword_recall: float
    hit_rate: float
    citation_validity: float | None
    degrade_rate: float
    average_duration_ms: int
    # 评测时使用的 RAG 提示词版本，用于把指标变化归因到提示词变更。
    prompt_version: str | None = None
    cases: list[EvaluationCaseResult] = Field(default_factory=list)


class RetrievalEvaluationService:
    """围绕 DocumentRAGService 执行离线评测，不依赖任何在线服务可用性。"""

    def __init__(self, settings: Settings, rag_service: DocumentRAGService | None = None) -> None:
        self.settings = settings
        self.rag_service = rag_service or DocumentRAGService(settings)

    def load_golden_set(self, path: Path | None = None) -> list[GoldenCase]:
        """读取标注集 JSON；默认路径 data/evaluation/golden_set.json，缺失时回退仓库内置标注集。

        兼容两种格式：裸用例数组，或带 "_说明" 元数据的 {"cases": [...]} 模板结构。
        显式传入 path 时文件必须存在，不做回退。
        """
        if path is not None:
            rows = json.loads(path.read_text(encoding="utf-8"))
        else:
            default_path = self.settings.data_dir / "evaluation" / "golden_set.json"
            target = default_path if default_path.exists() else DEFAULT_GOLDEN_SET_PATH
            rows = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(rows, dict):
            rows = rows.get("cases", [])
        return [GoldenCase.model_validate(row) for row in rows]

    def run(self, cases: list[GoldenCase]) -> EvaluationReport:
        """逐条执行问答并聚合指标；任何单条失败都记为未命中而不是中断评测。"""
        results: list[EvaluationCaseResult] = []
        for case in cases:
            started = time.perf_counter()
            try:
                response = self.rag_service.answer(
                    case.question, case.knowledge_base_id, case.document_names or None,
                )
            except Exception:
                logger.exception("评测用例执行异常 question=%s", case.question)
                response = DocumentRAGResponse(answer="评测执行异常", generation_backend="error")
            duration_ms = int((time.perf_counter() - started) * 1000)
            results.append(self._evaluate_case(case, response, duration_ms))

        total = len(results) or 1
        cited_results = [item for item in results if item.citations_used > 0]
        return EvaluationReport(
            total_cases=len(results),
            keyword_recall=round(sum(item.keyword_recall for item in results) / total, 4),
            hit_rate=round(sum(1 for item in results if item.full_hit) / total, 4),
            citation_validity=(
                round(sum(1 for item in cited_results if item.citations_valid) / len(cited_results), 4)
                if cited_results else None
            ),
            degrade_rate=round(sum(1 for item in results if item.degraded) / total, 4),
            average_duration_ms=int(sum(item.duration_ms for item in results) / total),
            prompt_version=RAG_ANSWER_PROMPT_VERSION,
            cases=results,
        )

    def _evaluate_case(self, case: GoldenCase, response: DocumentRAGResponse, duration_ms: int) -> EvaluationCaseResult:
        """把一次问答结果对齐到标注关键词，计算单条指标。"""
        corpus = "\n".join([response.answer, *[source.excerpt for source in response.sources]])
        matched = [keyword for keyword in case.expected_keywords if keyword in corpus]
        missing = [keyword for keyword in case.expected_keywords if keyword not in corpus]
        citation_numbers = DocumentRAGService._citation_numbers(response.answer)
        source_count = len(response.sources)
        citations_valid: bool | None = None
        if citation_numbers:
            citations_valid = all(1 <= number <= source_count for number in citation_numbers)
        return EvaluationCaseResult(
            question=case.question,
            keyword_recall=round(len(matched) / len(case.expected_keywords), 4),
            matched_keywords=matched,
            missing_keywords=missing,
            full_hit=not missing,
            citations_used=len(citation_numbers),
            citations_valid=citations_valid,
            degraded="抽取式降级" in response.generation_backend,
            duration_ms=duration_ms,
            generation_backend=response.generation_backend,
        )
