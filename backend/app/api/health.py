"""/api/health 健康检查（按 spec §7.2）。"""
from __future__ import annotations

import logging

from fastapi import APIRouter

from app.api.schemas import HealthResponse
from app.config import get_settings
from app.services.embedding_client import get_embedding_client
from app.services.milvus_client import MilvusError, get_milvus_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    milvus_status = "unknown"
    rows = 0
    try:
        store = get_milvus_store()
        store.connect(timeout=3)
        milvus_status = "ok"
        rows = store.count()
    except MilvusError as e:
        milvus_status = f"error: {e}"
    except Exception as e:
        milvus_status = f"error: {e}"

    try:
        dim = get_embedding_client().dim
    except Exception as e:  # noqa: BLE001
        dim = -1
        milvus_status = f"embedding_error: {e}"

    return HealthResponse(
        status="ok" if milvus_status == "ok" else "degraded",
        milvus=milvus_status,
        milvus_collection_rows=rows,
        embedding_dim=dim,
        db=settings.DATABASE_URL,
    )
