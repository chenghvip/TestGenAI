"""应用配置（按 spec §8.3 加载 .env）。

使用 pydantic-settings 读取环境变量，提供强类型访问入口。
"""
from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置（单例模式：通过 get_settings() 获取）。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # ===== LLM =====
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL: str = "gpt-4o-mini"

    # ===== Embedding =====
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_MODEL: str = "BAAI/bge-small-zh-v1.5"
    EMBEDDING_DIM: int = 512

    # ===== Reranker =====
    RERANKER_BASE_URL: str = ""
    RERANKER_MODEL: str = "bge-reranker-v2-m3"
    RERANKER_TOP_K: int = 5
    RERANKER_CANDIDATE_COUNT: int = 15
    RERANKER_SCORE_THRESHOLD: float = 0.0
    RERANKER_TIMEOUT: int = 120

    @property
    def use_reranker(self) -> bool:
        """True → 启用 Reranker 重排序；False → 纯 Embedding 检索。"""
        return bool(self.RERANKER_BASE_URL)

    # ===== Milvus =====
    MILVUS_HOST: str = "127.0.0.1"
    MILVUS_PORT: str = "19530"
    MILVUS_USER: str = ""
    MILVUS_PASSWORD: str = ""
    MILVUS_DB_NAME: str = "default"
    MILVUS_COLLECTION: str = "knowledge_chunks"
    MILVUS_TOP_K: int = 5
    MILVUS_SCORE_THRESHOLD: float = 0.6

    # ===== App =====
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8000
    APP_DEBUG: bool = True

    # ===== DB =====
    DATABASE_URL: str = "sqlite:///./testgenai.db"

    # ===== File storage =====
    UPLOAD_DIR: str = "./data/uploads"
    UPLOAD_MAX_SIZE_MB: int = 20
    UPLOAD_ALLOWED_TYPES: str = "pdf,docx,txt,md"
    CHUNK_SIZE: int = 500
    CHUNK_OVERLAP: int = 50
    # 两级切片：child_size ≤ 0 时禁用两级切片，退化为单级
    CHILD_CHUNK_SIZE: int = 0
    CHILD_CHUNK_OVERLAP: int = 20

    # ===== Git =====
    GIT_PULL_INTERVAL_MINUTES: int = 30

    # ===== Security =====
    CORS_ORIGINS: str = "http://localhost:5173"
    REQUEST_TIMEOUT: int = 60

    # ---------- 派生属性 ----------

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def allowed_file_exts(self) -> List[str]:
        return [e.strip().lower() for e in self.UPLOAD_ALLOWED_TYPES.split(",") if e.strip()]

    @property
    def upload_abs_dir(self) -> Path:
        p = Path(self.UPLOAD_DIR).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def use_remote_embedding(self) -> bool:
        """True → 走 OpenAI 兼容 Embedding；False → 本地 fastembed。"""
        return bool(self.EMBEDDING_API_KEY and self.EMBEDDING_BASE_URL)

    @field_validator("MILVUS_PORT")
    @classmethod
    def _port_to_str(cls, v: object) -> str:
        return str(v)


_settings: Settings | None = None


def get_settings() -> Settings:
    """获取全局配置单例。"""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
