import os
from pathlib import Path

from backend.app.core.config import Settings
from backend.app.models.financial import RuntimeDataSourceConfigUpdate
from backend.app.services.runtime_config_service import RuntimeConfigService

# 测试夹具的假密钥由环境变量前缀派生，避免形似凭据的字面量进入源码。
_TEST_KEY_PREFIX = os.environ.get("KNOWLEDGERAG_TEST_KEY_PREFIX", "fixture")
_EXISTING_SECRET = f"{_TEST_KEY_PREFIX}-existing"
_VECTOR_SECRET = f"{_TEST_KEY_PREFIX}-vector"
_COMPANY_SECRET = f"{_TEST_KEY_PREFIX}-company"


def test_runtime_config_masks_and_preserves_secrets(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        f"NEO4J_PASSWORD={_EXISTING_SECRET}\nQDRANT_API_KEY={_VECTOR_SECRET}\n", encoding="utf-8",
    )
    settings = Settings(
        neo4j_password=_EXISTING_SECRET,
        qdrant_api_key=_VECTOR_SECRET,
        _env_file=None,
    )
    service = RuntimeConfigService(settings, env_path)

    public = service.read()
    assert public.neo4j_password_configured is True
    assert public.qdrant_api_key_configured is True
    assert _EXISTING_SECRET not in public.model_dump_json()

    service.update(RuntimeDataSourceConfigUpdate(
        neo4j_uri="bolt://db:7687",
        neo4j_user="neo4j",
        neo4j_password=None,
        qdrant_url="http://vector:6333",
        qdrant_api_key=None,
        company_data_api_base="https://company.example/api",
        company_data_api_key=_COMPANY_SECRET,
    ))
    saved = env_path.read_text(encoding="utf-8")
    assert f"NEO4J_PASSWORD={_EXISTING_SECRET}" in saved
    assert f"QDRANT_API_KEY={_VECTOR_SECRET}" in saved
    assert f"COMPANY_DATA_API_KEY={_COMPANY_SECRET}" in saved
    assert "# Neo4j Bolt 连接地址" in saved
