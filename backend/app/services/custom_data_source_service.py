"""用户自定义第三方数据源：JSON 持久化、密钥脱敏与连通性测试。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path

import httpx

from backend.app.models.financial import (
    CustomDataSource,
    CustomDataSourceInput,
    DataSourceConnectionTestResult,
)


class CustomDataSourceService:
    """管理用户自由添加的第三方 API / RSS 数据源；密钥只写不读，接口层仅回传是否已配置。"""

    def __init__(self, data_dir: Path) -> None:
        """绑定存储文件并确保目录存在。"""
        self.store_path = data_dir / "custom_datasources.json"
        self._lock = threading.RLock()
        self._ensure_store()

    def list(self) -> list[CustomDataSource]:
        """返回全部自定义数据源（密钥脱敏）。"""
        with self._lock:
            return [self._to_public(item) for item in self._read_store()]

    def create(self, payload: CustomDataSourceInput) -> CustomDataSource:
        """新增一个自定义数据源。"""
        with self._lock:
            store = self._read_store()
            if any(item["name"] == payload.name.strip() for item in store):
                raise ValueError(f"已存在同名数据源：{payload.name.strip()}")
            now = datetime.now()
            record = {
                "id": f"custom-{uuid.uuid4().hex[:8]}",
                "name": payload.name.strip(),
                "type": payload.type,
                "endpoint": payload.endpoint.strip(),
                "sync_schedule": payload.sync_schedule or None,
                "enabled": payload.enabled,
                "api_key": payload.api_key or None,
                "created_at": now,
                "updated_at": now,
            }
            store.append(record)
            self._write_store(store)
            return self._to_public(record)

    def update(self, source_id: str, payload: CustomDataSourceInput) -> CustomDataSource:
        """更新自定义数据源；api_key 留空表示保留原值。"""
        with self._lock:
            store = self._read_store()
            record = self._find(store, source_id)
            new_name = payload.name.strip()
            if record["name"] != new_name and any(item["name"] == new_name for item in store):
                raise ValueError(f"已存在同名数据源：{new_name}")
            record["name"] = new_name
            record["type"] = payload.type
            record["endpoint"] = payload.endpoint.strip()
            record["sync_schedule"] = payload.sync_schedule or None
            record["enabled"] = payload.enabled
            if payload.api_key:
                record["api_key"] = payload.api_key
            record["updated_at"] = datetime.now()
            self._write_store(store)
            return self._to_public(record)

    def delete(self, source_id: str) -> None:
        """删除自定义数据源；不存在时抛出 KeyError。"""
        with self._lock:
            store = self._read_store()
            remaining = [item for item in store if item["id"] != source_id]
            if len(remaining) == len(store):
                raise KeyError(source_id)
            self._write_store(remaining)

    async def test(self, source_id: str) -> DataSourceConnectionTestResult:
        """对自定义数据源的接入地址发起一次 GET 请求，按 HTTP 状态判定连通性。"""
        with self._lock:
            record = self._find(self._read_store(), source_id)
        headers = {"Authorization": f"Bearer {record['api_key']}"} if record.get("api_key") else {}
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=True, headers=headers) as client:
                response = await client.get(record["endpoint"])
        except httpx.HTTPError as exc:
            return DataSourceConnectionTestResult(
                source_id=source_id,
                success=False,
                message=f"无法连接到 {record['endpoint']}（{exc.__class__.__name__}），请检查地址是否可达。",
                tested_at=datetime.now(),
            )
        if response.status_code < 400:
            return DataSourceConnectionTestResult(
                source_id=source_id,
                success=True,
                message=f"连接成功（HTTP {response.status_code}）。",
                tested_at=datetime.now(),
            )
        return DataSourceConnectionTestResult(
            source_id=source_id,
            success=False,
            message=f"服务返回 HTTP {response.status_code}，请检查接入地址和密钥。",
            tested_at=datetime.now(),
        )

    def _find(self, store: list[dict], source_id: str) -> dict:
        for item in store:
            if item["id"] == source_id:
                return item
        raise KeyError(source_id)

    def _to_public(self, record: dict) -> CustomDataSource:
        return CustomDataSource(
            id=record["id"],
            name=record["name"],
            type=record["type"],
            endpoint=record["endpoint"],
            sync_schedule=record.get("sync_schedule"),
            enabled=bool(record.get("enabled", True)),
            api_key_configured=bool(record.get("api_key")),
            created_at=record["created_at"],
            updated_at=record["updated_at"],
        )

    def _ensure_store(self) -> None:
        if not self.store_path.exists():
            self._write_store([])

    def _read_store(self) -> list[dict]:
        if not self.store_path.exists():
            return []
        try:
            payload = json.loads(self.store_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return payload.get("sources", []) if isinstance(payload, dict) else []

    def _write_store(self, sources: list[dict]) -> None:
        """原子写入，避免进程中断造成存储损坏。"""
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(dir=self.store_path.parent, suffix=".tmp")
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"sources": sources}, handle, ensure_ascii=False, indent=2, default=str)
            temp_path.replace(self.store_path)
        finally:
            temp_path.unlink(missing_ok=True)
