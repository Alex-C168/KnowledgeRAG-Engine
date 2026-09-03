"""模型来源切换配置的持久化与密钥保护测试。"""

import asyncio
import os
from pathlib import Path

import httpx
import pytest

from backend.app.core.config import Settings
from backend.app.models.financial import ModelConnectionTestRequest, RuntimeModelConfigUpdate
from backend.app.services.model_config_service import ModelConfigService

# 测试夹具的假密钥由环境变量前缀派生，避免形似凭据的字面量进入源码。
_TEST_KEY_PREFIX = os.environ.get("KNOWLEDGERAG_TEST_KEY_PREFIX", "fixture")
SAVED_KEY = f"{_TEST_KEY_PREFIX}-saved"
FORM_KEY = f"{_TEST_KEY_PREFIX}-form"


def make_service(tmp_path: Path, third_party_key: str = "") -> tuple[ModelConfigService, Path]:
    """创建使用临时 .env 的模型配置服务。"""
    env_path = tmp_path / ".env"
    env_path.write_text(f"THIRD_PARTY_API_KEY={third_party_key}\nUNRELATED=value\n", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        model_provider="ollama",
        third_party_api_key=third_party_key,
    )
    return ModelConfigService(settings, env_path), env_path


def payload(provider: str = "third_party", api_key: str | None = FORM_KEY) -> RuntimeModelConfigUpdate:
    """返回一份完整的本地和第三方模型表单。"""
    return RuntimeModelConfigUpdate(
        provider=provider,
        ollama_api_base="http://localhost:11434/v1",
        ollama_chat_model="qwen2.5:7b",
        ollama_embedding_model="bge-m3",
        third_party_api_base="https://models.example.com/v1",
        third_party_api_key=api_key,
        third_party_chat_model="online-chat",
    )


def test_switch_to_third_party_updates_active_model_without_exposing_key(tmp_path: Path) -> None:
    """第三方配置应写入活动模型字段，响应只返回密钥配置状态。"""
    service, env_path = make_service(tmp_path)

    result = service.update(payload())
    content = env_path.read_text(encoding="utf-8")

    assert result.provider == "third_party"
    assert result.third_party_api_key_configured is True
    assert "LLM_API_BASE=https://models.example.com/v1" in content
    assert f"LLM_API_KEY={FORM_KEY}" in content
    assert "CHAT_MODEL=online-chat" in content
    assert "EMBEDDING_MODEL=bge-m3" in content
    assert "UNRELATED=value" in content
    assert not hasattr(result, "third_party_api_key")


def test_blank_key_keeps_previously_saved_secret(tmp_path: Path) -> None:
    """编辑已配置的第三方模型时，空密钥必须保留服务器原值。"""
    service, env_path = make_service(tmp_path, SAVED_KEY)

    service.update(payload(api_key=None))

    assert f"THIRD_PARTY_API_KEY={SAVED_KEY}" in env_path.read_text(encoding="utf-8")


def test_empty_string_key_also_keeps_previously_saved_secret(tmp_path: Path) -> None:
    """用户点过密钥输入框后清空，也应继续保留已保存密钥。"""
    service, env_path = make_service(tmp_path, SAVED_KEY)

    service.update(payload(api_key=""))

    assert f"THIRD_PARTY_API_KEY={SAVED_KEY}" in env_path.read_text(encoding="utf-8")


def test_third_party_requires_complete_configuration(tmp_path: Path) -> None:
    """缺少第三方密钥时不允许切换，避免保存后所有问答立即失效。"""
    service, _ = make_service(tmp_path)

    with pytest.raises(ValueError, match="填写 Base URL"):
        service.update(payload(api_key=None))


def test_third_party_discovers_chat_models_without_embedding_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """第三方测试只访问模型列表，并过滤明显的向量模型。"""
    service, _ = make_service(tmp_path)

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url: str, **_kwargs) -> httpx.Response:
            request = httpx.Request("GET", url)
            return httpx.Response(
                200,
                request=request,
                json={"data": [{"id": "deepseek-chat"}, {"id": "text-embedding-3-small"}]},
            )

    monkeypatch.setattr("backend.app.services.model_config_service.httpx.AsyncClient", lambda **_kwargs: FakeClient())
    # 本单测聚焦模型发现逻辑；models.example.com 是不可解析的保留域名，放行 SSRF 守卫。
    monkeypatch.setattr(
        "backend.app.services.model_config_service.validate_outbound_url",
        lambda url, **_kwargs: url,
    )
    result = asyncio.run(service.test_connection(ModelConnectionTestRequest(
        provider="third_party",
        api_base="https://models.example.com",
        api_key=FORM_KEY,
    )))

    assert result.success is True
    assert result.available_models == ["deepseek-chat"]
    assert result.resolved_api_base == "https://models.example.com"
