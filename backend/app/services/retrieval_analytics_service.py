"""记录真实检索事件并生成检索分析指标。"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from backend.app.models.financial import (
    AnswerFeedbackStats,
    RetrievalAnalytics,
    RetrievalEvent,
)


class RetrievalAnalyticsService:
    """使用轻量 JSON 日志记录问答模式、后端、来源数量、响应时间和回答反馈。"""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "retrieval_events.json"
        self.feedback_path = data_dir / "answer_feedback.json"
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("[]\n", encoding="utf-8")
        if not self.feedback_path.exists():
            self.feedback_path.write_text("[]\n", encoding="utf-8")

    def record(self, question: str, mode: str, backend: str, source_count: int, duration_ms: int, success: bool = True) -> None:
        """追加一次真实查询，最多保留最近 500 条。"""
        with self._lock:
            records = self._read()
            records.append({
                "id": f"query-{uuid4().hex[:12]}",
                "question": question,
                "mode": mode,
                "backend": backend,
                "source_count": source_count,
                "duration_ms": duration_ms,
                "success": success,
                "created_at": datetime.now().isoformat(),
            })
            self.path.write_text(json.dumps(records[-500:], ensure_ascii=False, indent=2), encoding="utf-8")

    def summary(self) -> RetrievalAnalytics:
        """聚合真实日志，不推算不存在的召回率或命中率。"""
        events = [RetrievalEvent(**item) for item in self._read()]
        total = len(events)
        successful = sum(1 for item in events if item.success)
        avg_duration = round(sum(item.duration_ms for item in events) / total) if total else 0
        sourced = sum(1 for item in events if item.source_count > 0)
        mode_counts: dict[str, int] = {}
        backend_counts: dict[str, int] = {}
        for item in events:
            mode_counts[item.mode] = mode_counts.get(item.mode, 0) + 1
            backend_counts[item.backend] = backend_counts.get(item.backend, 0) + 1
        return RetrievalAnalytics(
            total_queries=total,
            successful_queries=successful,
            sourced_queries=sourced,
            average_duration_ms=avg_duration,
            mode_counts=mode_counts,
            backend_counts=backend_counts,
            recent_queries=list(reversed(events[-12:])),
        )

    def record_feedback(self, rating: str, question: str = "", mode: str = "") -> None:
        """记录一次回答反馈（点赞/点踩），最多保留最近 500 条。"""
        with self._lock:
            records = self._read_feedback()
            records.append({
                "rating": rating,
                "question": question,
                "mode": mode,
                "created_at": datetime.now().isoformat(),
            })
            self.feedback_path.write_text(json.dumps(records[-500:], ensure_ascii=False, indent=2), encoding="utf-8")

    def feedback_stats(self) -> "AnswerFeedbackStats":
        """聚合反馈数量，供检索分析页展示回答质量信号。"""
        records = self._read_feedback()
        up = sum(1 for item in records if item.get("rating") == "up")
        down = sum(1 for item in records if item.get("rating") == "down")
        return AnswerFeedbackStats(up=up, down=down, total=up + down)

    def _read_feedback(self) -> list[dict]:
        try:
            payload = json.loads(self.feedback_path.read_text(encoding="utf-8"))
            return payload if isinstance(payload, list) else []
        except Exception:
            return []

    def _read(self) -> list[dict]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            return payload if isinstance(payload, list) else []
        except Exception:
            return []
