"""持久化通用知识库及文档归属，供前端知识库中心使用。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from backend.app.models.financial import KnowledgeBase, KnowledgeBaseInput


class KnowledgeBaseService:
    """维护知识库元数据，并根据文档伴随元数据计算实时文档数量。"""

    def __init__(self, data_dir: Path, upload_dir: Path) -> None:
        self.path = data_dir / "knowledge_bases.json"
        self.upload_dir = upload_dir
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write([self._default_record()])

    def list(self) -> list[KnowledgeBase]:
        """返回知识库及实时文档数量，旧文档自动归入默认知识库。"""
        counts: dict[str, int] = {}
        for document in self.upload_dir.glob("*.md"):
            metadata_path = document.with_name(f"{document.stem}.metadata.json")
            knowledge_base_id = "default"
            if metadata_path.exists():
                try:
                    knowledge_base_id = str(json.loads(metadata_path.read_text(encoding="utf-8")).get("knowledge_base_id") or "default")
                except Exception:
                    pass
            counts[knowledge_base_id] = counts.get(knowledge_base_id, 0) + 1
        return [KnowledgeBase(**record, document_count=counts.get(record["id"], 0)) for record in self._read()]

    def create(self, payload: KnowledgeBaseInput) -> KnowledgeBase:
        """创建一个可接收文档的知识库。"""
        with self._lock:
            records = self._read()
            if any(item["name"].casefold() == payload.name.strip().casefold() for item in records):
                raise ValueError("知识库名称已存在。")
            now = datetime.now().isoformat()
            record = {
                "id": f"kb-{uuid4().hex[:12]}",
                "name": payload.name.strip(),
                "description": payload.description.strip(),
                "created_at": now,
                "updated_at": now,
            }
            records.append(record)
            self._write(records)
        return KnowledgeBase(**record, document_count=0)

    def update(self, knowledge_base_id: str, payload: KnowledgeBaseInput) -> KnowledgeBase:
        """更新知识库公开信息，不改变已归属文档。"""
        with self._lock:
            records = self._read()
            target = next((item for item in records if item["id"] == knowledge_base_id), None)
            if target is None:
                raise KeyError(knowledge_base_id)
            if any(item["id"] != knowledge_base_id and item["name"].casefold() == payload.name.strip().casefold() for item in records):
                raise ValueError("知识库名称已存在。")
            target.update(name=payload.name.strip(), description=payload.description.strip(), updated_at=datetime.now().isoformat())
            self._write(records)
        count = next((item.document_count for item in self.list() if item.id == knowledge_base_id), 0)
        return KnowledgeBase(**target, document_count=count)

    def delete(self, knowledge_base_id: str) -> None:
        """只允许删除空的非默认知识库，避免文档成为无归属数据。"""
        if knowledge_base_id == "default":
            raise ValueError("默认知识库不能删除。")
        current = next((item for item in self.list() if item.id == knowledge_base_id), None)
        if current is None:
            raise KeyError(knowledge_base_id)
        if current.document_count:
            raise ValueError("知识库中仍有文档，请先删除或迁移文档。")
        with self._lock:
            self._write([item for item in self._read() if item["id"] != knowledge_base_id])

    def exists(self, knowledge_base_id: str) -> bool:
        return any(item["id"] == knowledge_base_id for item in self._read())

    @staticmethod
    def _default_record() -> dict[str, str]:
        now = datetime.now().isoformat()
        return {"id": "default", "name": "默认知识库", "description": "系统默认的通用文档知识库", "created_at": now, "updated_at": now}

    def _read(self) -> list[dict[str, str]]:
        try:
            records = json.loads(self.path.read_text(encoding="utf-8"))
            return records if isinstance(records, list) and records else [self._default_record()]
        except Exception:
            return [self._default_record()]

    def _write(self, records: list[dict[str, str]]) -> None:
        fd, temporary = tempfile.mkstemp(prefix="knowledge-bases-", suffix=".json", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(records, handle, ensure_ascii=False, indent=2)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
