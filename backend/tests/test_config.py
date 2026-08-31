from backend.app.core.config import get_settings


def test_settings_defaults() -> None:
    settings = get_settings()
    assert settings.app_name == "KnowledgeRAG Engine"
    assert settings.chat_model
