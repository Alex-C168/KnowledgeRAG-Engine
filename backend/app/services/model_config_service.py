"""持久化模型来源配置，并在保存前验证 OpenAI 兼容端点。"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path

import httpx

from backend.app.core.config import Settings, get_settings, sensitive_env_note
from backend.app.core.http_guard import validate_outbound_url
from backend.app.models.financial import (
    ModelConnectionTestRequest,
    ModelConnectionTestResult,
    RuntimeModelConfig,
    RuntimeModelConfigUpdate,
)


class ModelConfigService:
    """管理本地 Ollama 与第三方 OpenAI 兼容模型，读取时不返回密钥明文。"""

    COMMENTS = {
        "MODEL_PROVIDER": "# 当前模型来源：ollama（本地）或 third_party（第三方 OpenAI 兼容 API）",
        "OLLAMA_API_BASE": "# 本地 Ollama 的 OpenAI 兼容 Base URL",
        "OLLAMA_CHAT_MODEL": "# 本地 Ollama 对话模型名称",
        "OLLAMA_EMBEDDING_MODEL": "# 本地 Ollama 向量模型名称",
        "THIRD_PARTY_API_BASE": "# 第三方模型服务的 OpenAI 兼容 Base URL",
        "THIRD_PARTY_API_KEY": sensitive_env_note("第三方模型服务访问密钥"),
        "THIRD_PARTY_CHAT_MODEL": "# 第三方对话模型名称",
        "LLM_API_BASE": "# 当前实际使用的 OpenAI 兼容 Base URL（由模型设置自动维护）",
        "LLM_API_KEY": "# 当前实际使用的模型密钥（由模型设置自动维护）",
        "CHAT_MODEL": "# 当前实际使用的对话模型（由模型设置自动维护）",
        "EMBEDDING_MODEL": "# 当前实际使用的向量模型（由模型设置自动维护）",
    }

    def __init__(self, settings: Settings, env_path: Path | None = None) -> None:
        """绑定当前配置快照和项目根目录下的 .env。"""
        self.settings = settings
        self.env_path = env_path or Path(__file__).resolve().parents[3] / ".env"

    def read(self) -> RuntimeModelConfig:
        """返回两套模型地址和名称，第三方密钥仅返回配置状态。"""
        return RuntimeModelConfig(
            provider=self._provider(self.settings.model_provider),
            ollama_api_base=self.settings.ollama_api_base,
            ollama_chat_model=self.settings.ollama_chat_model,
            ollama_embedding_model=self.settings.ollama_embedding_model,
            third_party_api_base=self.settings.third_party_api_base,
            third_party_chat_model=self.settings.third_party_chat_model,
            third_party_api_key_configured=bool(self.settings.third_party_api_key),
        )

    def update(self, payload: RuntimeModelConfigUpdate) -> RuntimeModelConfig:
        """保存两套配置，并把所选来源同步为 RAG 当前实际使用的模型参数。"""
        current = self._read_values()
        submitted_secret = payload.third_party_api_key.strip() if payload.third_party_api_key else ""
        secret = submitted_secret or current.get("THIRD_PARTY_API_KEY", "")
        ollama_base = payload.ollama_api_base.strip().rstrip("/")
        third_base = payload.third_party_api_base.strip().rstrip("/")
        if payload.provider == "third_party":
            if not third_base or not secret or not payload.third_party_chat_model.strip():
                raise ValueError("启用第三方模型前，请填写 Base URL、API Key，并从测试结果中选择对话模型。")
            active_base = third_base
            active_key = secret
            active_chat = payload.third_party_chat_model.strip()
        else:
            active_base = ollama_base
            active_key = "ollama"
            active_chat = payload.ollama_chat_model.strip()

        # 无论对话模型来源如何，文档向量都固定由本地 Ollama 生成。
        active_embedding = payload.ollama_embedding_model.strip()

        values = {
            "MODEL_PROVIDER": payload.provider,
            "OLLAMA_API_BASE": ollama_base,
            "OLLAMA_CHAT_MODEL": payload.ollama_chat_model.strip(),
            "OLLAMA_EMBEDDING_MODEL": payload.ollama_embedding_model.strip(),
            "THIRD_PARTY_API_BASE": third_base,
            "THIRD_PARTY_API_KEY": secret,
            "THIRD_PARTY_CHAT_MODEL": payload.third_party_chat_model.strip(),
            "LLM_API_BASE": active_base,
            "LLM_API_KEY": active_key,
            "CHAT_MODEL": active_chat,
            "EMBEDDING_MODEL": active_embedding,
        }
        self._write_values(values)
        get_settings.cache_clear()
        return RuntimeModelConfig(
            provider=payload.provider,
            ollama_api_base=values["OLLAMA_API_BASE"],
            ollama_chat_model=values["OLLAMA_CHAT_MODEL"],
            ollama_embedding_model=values["OLLAMA_EMBEDDING_MODEL"],
            third_party_api_base=values["THIRD_PARTY_API_BASE"],
            third_party_chat_model=values["THIRD_PARTY_CHAT_MODEL"],
            third_party_api_key_configured=bool(values["THIRD_PARTY_API_KEY"]),
        )

    async def test_connection(self, payload: ModelConnectionTestRequest) -> ModelConnectionTestResult:
        """第三方自动发现模型；本地 Ollama 执行对话与向量连通性测试。"""
        secret = payload.api_key.strip() if payload.api_key else ""
        if payload.provider == "third_party" and not secret:
            secret = self.settings.third_party_api_key
        if payload.provider == "third_party" and not secret:
            return self._result(False, "第三方 API Key 未配置。")

        headers = {"Content-Type": "application/json"}
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        base = payload.api_base.strip().rstrip("/")
        # 模型地址由前端表单提交，属于用户可控 URL：出站前强制 SSRF 校验。
        try:
            validate_outbound_url(base, allow_private=self.settings.llm_allow_private_endpoints)
        except ValueError as exc:
            return self._result(False, f"模型地址不合法：{exc}")
        try:
            if payload.provider == "third_party":
                return await self._discover_models(base, headers)
            if not payload.chat_model.strip() or not payload.embedding_model.strip():
                return self._result(False, "请填写本地对话模型和向量模型名称。")
            async with httpx.AsyncClient(timeout=45, follow_redirects=True, trust_env=False) as client:
                chat = await client.post(
                    f"{base}/chat/completions",
                    headers=headers,
                    json={
                        "model": payload.chat_model.strip(),
                        "messages": [{"role": "user", "content": "只回复 OK"}],
                        "temperature": 0,
                        "max_tokens": 3,
                    },
                )
                self._raise_model_error(chat, "对话模型")
                embedding = await client.post(
                    f"{base}/embeddings",
                    headers=headers,
                    json={"model": payload.embedding_model.strip(), "input": ["连接测试"]},
                )
                self._raise_model_error(embedding, "向量模型")
                vectors = embedding.json().get("data", [])
                if not vectors or not vectors[0].get("embedding"):
                    return self._result(False, "向量模型响应中没有 embedding 数据。")
            return self._result(
                True,
                "本地对话模型与向量模型测试成功，可以保存并切换使用。",
                [payload.chat_model.strip()],
                base,
            )
        except Exception as exc:
            detail = str(exc).strip() or exc.__class__.__name__
            if "timed out" in detail.lower() or "timeout" in detail.lower():
                detail = "连接超时，请检查模型服务、网络和模型名称。"
            elif "connection refused" in detail.lower() or "all connection attempts failed" in detail.lower():
                detail = "无法连接模型服务，请确认地址和端口正确。"
            return self._result(False, f"模型测试失败：{detail[:500]}")

    async def _discover_models(self, base: str, headers: dict[str, str]) -> ModelConnectionTestResult:
        """从 OpenAI 兼容 `/models` 接口发现当前账号可用的对话模型。"""
        candidates = [f"{base}/models"]
        if not base.lower().endswith("/v1"):
            candidates.append(f"{base}/v1/models")
        last_error = "未找到兼容的 /models 接口。"
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, trust_env=False) as client:
            for endpoint in dict.fromkeys(candidates):
                response = await client.get(endpoint, headers=headers)
                if response.status_code in {401, 403}:
                    return self._result(False, f"身份验证失败（HTTP {response.status_code}），请检查 API Key。")
                if not response.is_success:
                    last_error = f"{endpoint} 返回 HTTP {response.status_code}"
                    continue
                payload = response.json()
                data = payload.get("data", []) if isinstance(payload, dict) else []
                model_ids = sorted({str(item.get("id", "")).strip() for item in data if isinstance(item, dict) and item.get("id")})
                chat_models = [model for model in model_ids if self._looks_like_chat_model(model)]
                if not chat_models:
                    chat_models = model_ids
                if chat_models:
                    resolved_base = endpoint.removesuffix("/models")
                    return self._result(
                        True,
                        f"已发现 {len(chat_models)} 个可用对话模型，请从下拉框选择。",
                        chat_models,
                        resolved_base,
                    )
                last_error = "模型列表为空，请确认当前 API Key 具有模型访问权限。"
        return self._result(False, f"模型发现失败：{last_error}")

    @staticmethod
    def _looks_like_chat_model(model_id: str) -> bool:
        """过滤明显属于向量、语音、图片或重排用途的非对话模型。"""
        lowered = model_id.lower()
        excluded = ("embedding", "embed", "rerank", "tts", "whisper", "dall-e", "image", "moderation", "audio")
        return not any(token in lowered for token in excluded)

    @staticmethod
    def _raise_model_error(response: httpx.Response, label: str) -> None:
        """把模型接口的 HTTP 错误转换为包含阶段信息的中文异常。"""
        if response.is_success:
            return
        if response.status_code in {401, 403}:
            raise ValueError(f"{label}身份验证失败（HTTP {response.status_code}），请检查 API Key。")
        detail = response.text[:240].strip()
        raise ValueError(f"{label}返回 HTTP {response.status_code}：{detail}")

    @staticmethod
    def _provider(value: str) -> str:
        """兼容旧配置中的未知值，默认回退到本地 Ollama。"""
        return "third_party" if value == "third_party" else "ollama"

    @staticmethod
    def _result(
        success: bool,
        message: str,
        available_models: list[str] | None = None,
        resolved_api_base: str = "",
    ) -> ModelConnectionTestResult:
        """构造统一的模型测试结果。"""
        return ModelConnectionTestResult(
            success=success,
            message=message,
            tested_at=datetime.now(),
            available_models=available_models or [],
            resolved_api_base=resolved_api_base,
        )

    def _read_values(self) -> dict[str, str]:
        """读取已有环境变量，供空密钥表单保留原值。"""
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
        """保留其他配置，通过临时文件原子替换托管的模型配置项。"""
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
            output.append("# 模型接入配置（可在前端“系统设置 -> 模型接入”修改）")
            for key in updates:
                if key not in written:
                    output.extend([self.COMMENTS[key], f"{key}={updates[key]}"])

        self.env_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".env.", dir=self.env_path.parent, text=True)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(output).rstrip() + "\n")
            os.replace(temporary, self.env_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
