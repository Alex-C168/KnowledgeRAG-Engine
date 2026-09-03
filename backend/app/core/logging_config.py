"""统一日志配置：控制台 + 滚动文件双通道，LLM 调用等关键链路的分类日志依赖于此。"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(log_dir: Path, level: int = logging.INFO) -> None:
    """幂等地配置根日志器；重复调用（如测试环境多次导入）不会叠加 handler。"""
    root = logging.getLogger()
    if getattr(root, "_knowledgerag_configured", False):
        return
    root.setLevel(level)
    formatter = logging.Formatter(_FORMAT)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)
    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_dir / "backend.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    root._knowledgerag_configured = True
