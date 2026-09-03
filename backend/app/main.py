"""FastAPI 应用入口：装配跨域中间件并挂载当前 v1 业务路由。"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.v1 import router as v1_router
from backend.app.core.config import get_settings
from backend.app.core.logging_config import configure_logging


settings = get_settings()
configure_logging(settings.data_dir / "logs")

app = FastAPI(title=settings.app_name, version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["System"])
def health():
    """提供不依赖数据库的进程健康检查，供启动脚本判断后端是否就绪。"""
    return {
        "app": settings.app_name,
        "status": "ok",
        "environment": settings.environment,
        "api_version": "v1",
    }


app.include_router(v1_router)
