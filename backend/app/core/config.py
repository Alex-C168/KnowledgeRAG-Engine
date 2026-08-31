"""集中定义环境变量、目录和外部服务连接参数。"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置模型；默认值适合本地开发，生产值从项目根目录 .env 覆盖。"""
    app_name: str = "KnowledgeRAG Engine"
    environment: str = "development"

    llm_api_key: str = "ollama"
    llm_api_base: str = "http://localhost:11434/v1"
    chat_model: str = "qwen2.5:7b"
    embedding_model: str = "bge-m3"
    model_provider: str = "ollama"
    ollama_api_base: str = "http://localhost:11434/v1"
    ollama_chat_model: str = "qwen2.5:7b"
    ollama_embedding_model: str = "bge-m3"
    third_party_api_base: str = ""
    third_party_api_key: str = ""
    third_party_chat_model: str = ""

    data_dir: Path = Field(default=Path("./data"))
    upload_dir: Path = Field(default=Path("./data/documents"))

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    rag_collection_name: str = "knowledgerag_document_chunks"
    rag_chunk_size: int = 900
    rag_chunk_overlap: int = 160
    rag_top_k: int = 5
    # HyDE 查询改写：检索前先让对话模型生成假设性原文，提升语义召回。
    rag_hyde_enabled: bool = True
    # LLM 结构化抽取：默认关闭以控制成本；开启后正则+词典结果作为校验层。
    llm_extraction_enabled: bool = False
    # Neo4j 镜像开关：凭据齐全时把本地 JSON 图谱镜像写入 Neo4j。
    neo4j_mirror_enabled: bool = True
    company_data_api_base: str = ""
    company_data_api_key: str = ""
    announcement_api_base: str = ""
    announcement_api_key: str = ""
    announcement_sync_schedule: str = ""
    finance_rss_url: str = ""
    finance_rss_sync_schedule: str = ""

    backend_cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        """把逗号分隔的跨域来源转换成 FastAPI 中间件需要的列表。"""
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """创建并缓存配置，同时确保运行所需目录存在。"""
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    return settings
