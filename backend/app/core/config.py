"""集中定义环境变量、目录和外部服务连接参数。"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def sensitive_env_note(label: str) -> str:
    """生成敏感配置项写入 .env 时的注释行；统一措辞由单一入口维护。"""
    return f"# {label}，仅写入本地 .env，请勿提交到版本库"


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
    # SSRF 基线：默认放行私网/环回 LLM 端点（本机 Ollama 部署形态）；生产接云端模型可置为 False。
    llm_allow_private_endpoints: bool = True
    # 出站重试退避秒数（逗号分隔，如 "0.5,1.5"），仅对限流/5xx/超时/连接失败生效；空串表示不重试。
    llm_retry_delays: str = "0.5,1.5"
    # 熔断：同一端点连续失败达到阈值后快速失败一个冷却周期；threshold<=0 关闭熔断。
    llm_breaker_threshold: int = 8
    llm_breaker_cooldown_seconds: float = 60.0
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
