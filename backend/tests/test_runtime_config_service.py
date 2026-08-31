from pathlib import Path

from backend.app.core.config import Settings
from backend.app.models.financial import RuntimeDataSourceConfigUpdate
from backend.app.services.runtime_config_service import RuntimeConfigService


def test_runtime_config_masks_and_preserves_secrets(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("NEO4J_PASSWORD=existing-secret\nQDRANT_API_KEY=vector-secret\n", encoding="utf-8")
    settings = Settings(
        neo4j_password="existing-secret",
        qdrant_api_key="vector-secret",
        _env_file=None,
    )
    service = RuntimeConfigService(settings, env_path)

    public = service.read()
    assert public.neo4j_password_configured is True
    assert public.qdrant_api_key_configured is True
    assert "existing-secret" not in public.model_dump_json()

    service.update(RuntimeDataSourceConfigUpdate(
        neo4j_uri="bolt://db:7687",
        neo4j_user="neo4j",
        neo4j_password=None,
        qdrant_url="http://vector:6333",
        qdrant_api_key=None,
        company_data_api_base="https://company.example/api",
        company_data_api_key="company-secret",
    ))
    saved = env_path.read_text(encoding="utf-8")
    assert "NEO4J_PASSWORD=existing-secret" in saved
    assert "QDRANT_API_KEY=vector-secret" in saved
    assert "COMPANY_DATA_API_KEY=company-secret" in saved
    assert "# Neo4j Bolt 连接地址" in saved
