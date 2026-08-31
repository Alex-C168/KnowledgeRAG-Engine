"""离线运行 RAG 评测：读取标注集，输出召回率/命中率/引用有效率/降级率报告。

用法（项目根目录）：
    python scripts/run_rag_evaluation.py
    python scripts/run_rag_evaluation.py --golden-set data/evaluation/golden_set.json --output data/evaluation/report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.services.evaluation_service import RetrievalEvaluationService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="离线评测文档 RAG 检索与引用质量")
    parser.add_argument("--golden-set", type=Path, default=None, help="标注集 JSON 路径，默认 data/evaluation/golden_set.json")
    parser.add_argument("--output", type=Path, default=None, help="把报告写入指定 JSON 文件")
    args = parser.parse_args()

    service = RetrievalEvaluationService(get_settings())
    cases = service.load_golden_set(args.golden_set) if args.golden_set else service.load_golden_set()
    if not cases:
        print("标注集为空：请先在 golden_set.json 中添加评测用例。")
        return 1
    report = service.run(cases)
    payload = json.dumps(report.model_dump(), ensure_ascii=False, indent=2)
    print(payload)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
