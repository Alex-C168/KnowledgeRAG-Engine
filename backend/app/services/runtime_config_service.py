"""安全读写前端可编辑的数据源配置，并执行即时连通性测试。"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path

import httpx
from neo4j import AsyncGraphDatabase

from backend.app.core.config import Settings, get_settings, sensitive_env_note
from backend.app.models.financial import (
    DataSourceConnectionTestRequest,
    DataSourceConnectionTestResult,
    RuntimeDataSourceConfig,
    RuntimeDataSourceConfigUpdate,
)


class RuntimeConfigService:
    """只持久化允许从 UI 修改的连接字段，读取时不回传密钥明文。"""

    COMMENTS = {
        "NEO4J_URI": "# Neo4j Bolt 连接地址，例如 bolt://localhost:7687",
        "NEO4J_USER": "# Neo4j 登录用户名",
        "NEO4J_PASSWORD": sensitive_env_note("Neo4j 登录口令"),
        "QDRANT_URL": "# Qdrant 服务地址，例如 http://localhost:6333",
        "QDRANT_API_KEY": sensitive_env_note("Qdrant 访问密钥"),
        "COMPANY_DATA_API_BASE": "# 企业工商/关系数据服务的 Base URL",
        "COMPANY_DATA_API_KEY": sensitive_env_note("企业数据服务访问密钥"),
        "ANNOUNCEMENT_API_BASE": "# 公告 REST API 的 Base URL",
        "ANNOUNCEMENT_API_KEY": sensitive_env_note("公告服务访问密钥"),
        "ANNOUNCEMENT_SYNC_SCHEDULE": "# 公告同步计划（Cron 表达式或文字说明）",
        "FINANCE_RSS_URL": "# 财经新闻 RSS/Atom 订阅地址",
        "FINANCE_RSS_SYNC_SCHEDULE": "# RSS 同步计划（Cron 表达式或文字说明）",
    }

    def __init__(self, settings: Settings, env_path: Path | None = None) -> None:
        """绑定当前配置快照和需要原子更新的 .env 路径。"""
        self.settings = settings
        self.env_path = env_path or Path(__file__).resolve().parents[3] / ".env"

    def read(self) -> RuntimeDataSourceConfig:
        """返回地址、用户名和“密钥是否已配置”状态。"""
        return RuntimeDataSourceConfig(
            neo4j_uri=self.settings.neo4j_uri,
            neo4j_user=self.settings.neo4j_user,
            neo4j_password_configured=bool(self.settings.neo4j_password),
            qdrant_url=self.settings.qdrant_url,
            qdrant_api_key_configured=bool(self.settings.qdrant_api_key),
            company_data_api_base=self.settings.company_data_api_base,
            company_data_api_key_configured=bool(self.settings.company_data_api_key),
            announcement_api_base=self.settings.announcement_api_base,
            announcement_api_key_configured=bool(self.settings.announcement_api_key),
            announcement_sync_schedule=self.settings.announcement_sync_schedule,
            finance_rss_url=self.settings.finance_rss_url,
            finance_rss_sync_schedule=self.settings.finance_rss_sync_schedule,
        )

    def update(self, payload: RuntimeDataSourceConfigUpdate) -> RuntimeDataSourceConfig:
        """合并表单与原密钥，原子写入 .env，并清除配置缓存。"""
        current = self._read_values()
        values = {
            "NEO4J_URI": payload.neo4j_uri.strip(),
            "NEO4J_USER": payload.neo4j_user.strip(),
            "NEO4J_PASSWORD": current.get("NEO4J_PASSWORD", "") if payload.neo4j_password is None else payload.neo4j_password,
            "QDRANT_URL": payload.qdrant_url.strip(),
            "QDRANT_API_KEY": current.get("QDRANT_API_KEY", "") if payload.qdrant_api_key is None else payload.qdrant_api_key,
            "COMPANY_DATA_API_BASE": payload.company_data_api_base.strip(),
            "COMPANY_DATA_API_KEY": current.get("COMPANY_DATA_API_KEY", "") if payload.company_data_api_key is None else payload.company_data_api_key,
            "ANNOUNCEMENT_API_BASE": payload.announcement_api_base.strip(),
            "ANNOUNCEMENT_API_KEY": current.get("ANNOUNCEMENT_API_KEY", "") if payload.announcement_api_key is None else payload.announcement_api_key,
            "ANNOUNCEMENT_SYNC_SCHEDULE": payload.announcement_sync_schedule.strip(),
            "FINANCE_RSS_URL": payload.finance_rss_url.strip(),
            "FINANCE_RSS_SYNC_SCHEDULE": payload.finance_rss_sync_schedule.strip(),
        }
        self._write_values(values)
        get_settings.cache_clear()
        return RuntimeDataSourceConfig(
            neo4j_uri=values["NEO4J_URI"],
            neo4j_user=values["NEO4J_USER"],
            neo4j_password_configured=bool(values["NEO4J_PASSWORD"]),
            qdrant_url=values["QDRANT_URL"],
            qdrant_api_key_configured=bool(values["QDRANT_API_KEY"]),
            company_data_api_base=values["COMPANY_DATA_API_BASE"],
            company_data_api_key_configured=bool(values["COMPANY_DATA_API_KEY"]),
            announcement_api_base=values["ANNOUNCEMENT_API_BASE"],
            announcement_api_key_configured=bool(values["ANNOUNCEMENT_API_KEY"]),
            announcement_sync_schedule=values["ANNOUNCEMENT_SYNC_SCHEDULE"],
            finance_rss_url=values["FINANCE_RSS_URL"],
            finance_rss_sync_schedule=values["FINANCE_RSS_SYNC_SCHEDULE"],
        )

    async def test_connection(self, payload: DataSourceConnectionTestRequest) -> DataSourceConnectionTestResult:
        """按数据源类型验证认证和连通性，并把网络异常转换成中文提示。"""
        secret = payload.secret
        if secret is None:
            secret = {
                "neo4j": self.settings.neo4j_password,
                "qdrant": self.settings.qdrant_api_key,
                "company": self.settings.company_data_api_key,
                "announcement": self.settings.announcement_api_key,
            }.get(payload.source_id, "")
        try:
            if payload.source_id == "neo4j":
                if not secret:
                    return self._test_result(payload.source_id, False, "Neo4j 密码未配置。")
                driver = AsyncGraphDatabase.driver(
                    payload.endpoint,
                    auth=(payload.username or "neo4j", secret),
                    connection_timeout=6,
                )
                try:
                    await driver.verify_connectivity()
                finally:
                    await driver.close()
                return self._test_result(payload.source_id, True, "Neo4j 连接和身份验证成功。")

            headers: dict[str, str] = {}
            if secret:
                headers = {"api-key": secret, "Authorization": f"Bearer {secret}"}
            target = payload.endpoint.rstrip("/")
            if payload.source_id == "qdrant":
                target = f"{target}/collections"
            async with httpx.AsyncClient(timeout=6, follow_redirects=True, trust_env=False) as client:
                response = await client.get(target, headers=headers)
            if response.is_success:
                label = "RSS 地址可访问" if payload.source_id == "rss" else "服务连接和身份验证成功"
                return self._test_result(payload.source_id, True, f"{label}（HTTP {response.status_code}）。")
            if response.status_code in {401, 403}:
                return self._test_result(payload.source_id, False, f"身份验证失败（HTTP {response.status_code}），请检查 API Key。")
            if response.status_code == 404:
                return self._test_result(payload.source_id, False, "服务地址不存在（HTTP 404）。请从云平台控制台重新复制当前集群端点，并确认集群正在运行。")
            return self._test_result(payload.source_id, False, f"服务返回 HTTP {response.status_code}。")
        except Exception as exc:
            detail = str(exc).strip() or exc.__class__.__name__
            if "dns resolve" in detail.lower() or "getaddrinfo failed" in detail.lower():
                detail = "域名无法解析。请从云平台控制台重新复制连接地址，并确认实例仍然存在且处于运行状态。"
            elif "all connection attempts failed" in detail.lower() or "connection refused" in detail.lower():
                detail = "无法连接到服务。请确认服务已经启动、端口填写正确，并检查防火墙设置。"
            elif "timed out" in detail.lower() or "timeout" in detail.lower():
                detail = "连接超时。请检查服务地址、网络或代理设置。"
            return self._test_result(payload.source_id, False, f"连接失败：{detail[:300]}")

    @staticmethod
    def _test_result(source_id: str, success: bool, message: str) -> DataSourceConnectionTestResult:
        """创建带当前时间的统一测试结果。"""
        return DataSourceConnectionTestResult(source_id=source_id, success=success, message=message, tested_at=datetime.now())

    def _read_values(self) -> dict[str, str]:
        """读取 .env 中已有键值，忽略注释和无效行。"""
        values: dict[str, str] = {}
        if not self.env_path.exists():
            return values
        for line in self.env_path.read_text(encoding="utf-8-sig").splitlines():
            if "=" not in line or line.lstrip().startswith("#"):
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value
        return values

    def _write_values(self, updates: dict[str, str]) -> None:
        """保留非托管配置，为托管项补充注释后通过临时文件原子替换。"""
        lines = self.env_path.read_text(encoding="utf-8-sig").splitlines() if self.env_path.exists() else []
        managed = set(updates)
        output: list[str] = []
        written: set[str] = set()
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else ""
            if key in managed:
                if key not in written:
                    output.extend([self.COMMENTS[key], f"{key}={updates[key]}"])
                    written.add(key)
                continue
            if line.strip() in self.COMMENTS.values():
                continue
            output.append(line)
        if written != managed:
            if output and output[-1].strip():
                output.append("")
            output.append("# 数据源连接配置（可在前端“数据源”页面修改）")
            for key in updates:
                if key not in written:
                    output.extend([self.COMMENTS[key], f"{key}={updates[key]}"])

        self.env_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".env.", dir=self.env_path.parent, text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(output).rstrip() + "\n")
            os.replace(temp_name, self.env_path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
