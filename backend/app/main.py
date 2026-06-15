"""FastAPI 入口（按 spec §5.1）。"""
from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy import inspect as sa_inspect

from app.api import chat as chat_router
from app.api import export as export_router
from app.api import git_repos as git_repos_router
from app.api import health as health_router
from app.api import knowledge as knowledge_router
from app.api import knowledge_bases as knowledge_bases_router
from app.config import get_settings
from app.db.database import get_engine, get_session_factory, init_db
from app.db.models import (
    DEFAULT_KB_ID,
    DOC_STATUS_READY,
    KnowledgeBase,
    KnowledgeDocument,
)
from app.services.embedding_client import EmbeddingError, get_embedding_client
from app.services.milvus_client import MilvusError, get_milvus_store
from app.services.rag_engine import ingest_document

# ---- 日志 ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _column_exists(conn, table: str, column: str) -> bool:
    """跨方言：检查列是否存在（用于幂等迁移）。SQLite 用 PRAGMA，MySQL 走 information_schema。"""
    engine = get_engine()
    insp = sa_inspect(engine)
    try:
        cols = insp.get_columns(table)
    except Exception:  # noqa: BLE001
        return False
    return any(c.get("name") == column for c in cols)


def _index_exists(conn, table: str, index_name: str) -> bool:
    """跨方言：检查索引是否存在。"""
    engine = get_engine()
    insp = sa_inspect(engine)
    try:
        idxs = insp.get_indexes(table)
    except Exception:  # noqa: BLE001
        return False
    return any(i.get("name") == index_name for i in idxs)


def _run_schema_migrations() -> None:
    """v1.2 起的 schema 增量迁移（幂等，跨 SQLite / MySQL）。

    knowledge_documents 新增：
    - kb_id        TEXT NOT NULL DEFAULT 'kb_default'  + 外键
    - chunk_size   INTEGER NOT NULL DEFAULT 0
    - chunk_overlap INTEGER NOT NULL DEFAULT 0
    """
    engine = get_engine()
    with engine.begin() as conn:
        # kb_id
        if not _column_exists(conn, "knowledge_documents", "kb_id"):
            logger.info("migration: ADD COLUMN knowledge_documents.kb_id")
            conn.execute(text(
                "ALTER TABLE knowledge_documents "
                "ADD COLUMN kb_id VARCHAR(64) NOT NULL DEFAULT 'kb_default'"
            ))
        # chunk_size
        if not _column_exists(conn, "knowledge_documents", "chunk_size"):
            logger.info("migration: ADD COLUMN knowledge_documents.chunk_size")
            conn.execute(text(
                "ALTER TABLE knowledge_documents "
                "ADD COLUMN chunk_size INTEGER NOT NULL DEFAULT 0"
            ))
        # chunk_overlap
        if not _column_exists(conn, "knowledge_documents", "chunk_overlap"):
            logger.info("migration: ADD COLUMN knowledge_documents.chunk_overlap")
            conn.execute(text(
                "ALTER TABLE knowledge_documents "
                "ADD COLUMN chunk_overlap INTEGER NOT NULL DEFAULT 0"
            ))
        # 索引（kb_id 上加一个常用过滤索引；MySQL 无 IF NOT EXISTS，用元数据查）
        if not _index_exists(conn, "knowledge_documents", "idx_kb_docs_kb_id"):
            try:
                conn.execute(text(
                    "CREATE INDEX idx_kb_docs_kb_id ON knowledge_documents(kb_id)"
                ))
            except Exception:  # noqa: BLE001
                pass


def _run_data_migrations() -> None:
    """启动期数据迁移（v1.2：引入 KnowledgeBase）。

    1. 若默认 KB 不存在则创建
    2. 旧 doc 的 kb_id 为空字符串的回填为默认 KB
    3. 按实际 doc/chunk 数同步 KB 冗余字段
    """
    Session = get_session_factory()
    with Session() as db:
        # 1) 默认 KB
        default_kb = db.get(KnowledgeBase, DEFAULT_KB_ID)
        if not default_kb:
            default_kb = knowledge_bases_router.ensure_default_kb(db)
            logger.info("migration: created default KB %s", DEFAULT_KB_ID)

        # 2) 旧 doc 回填（仅针对空串；NULL 已被 schema DEFAULT 兜底）
        orphan_docs = db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.kb_id == "")
        ).scalars().all()
        if orphan_docs:
            for d in orphan_docs:
                d.kb_id = DEFAULT_KB_ID
            db.commit()
            logger.info(
                "migration: backfilled %d orphan docs → %s",
                len(orphan_docs), DEFAULT_KB_ID,
            )

        # 3) 同步 KB 计数
        all_kbs = db.execute(select(KnowledgeBase)).scalars().all()
        for kb in all_kbs:
            docs = db.execute(
                select(KnowledgeDocument).where(KnowledgeDocument.kb_id == kb.id)
            ).scalars().all()
            kb.doc_count = len(docs)
            kb.chunk_count = sum((d.chunk_count or 0) for d in docs)
        db.commit()


def _run_milvus_migration() -> None:
    """v1.2 Milvus schema 迁移：旧 collection 无 kb_id 字段 → 重建并重新入库。"""
    try:
        store = get_milvus_store()
    except MilvusError as e:
        logger.warning("milvus not available, skip migration: %s", e)
        return

    if not store.has_collection():
        # 新部署，ensure_collection 会创建带 kb_id 的版本
        store.ensure_collection()
        return

    if store.has_kb_id_field():
        logger.info("Milvus collection already has kb_id, skip migration")
        return

    # 旧 schema：drop 后重建，并触发所有 ready 文档的重新入库
    logger.warning("Milvus collection lacks kb_id field, recreating...")
    store.drop_collection()
    store.ensure_collection()
    logger.warning("Milvus collection recreated with kb_id field")

    # 重新入库所有 ready 文档（按 SQLite 中 chunk_size/overlap）
    Session = get_session_factory()
    with Session() as db:
        ready_docs = db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.status == DOC_STATUS_READY)
        ).scalars().all()
    logger.warning("Re-ingesting %d ready docs into new Milvus schema...", len(ready_docs))
    for d in ready_docs:
        # 关键：先把状态重置为 processing，否则 ingest_document 会 early-return
        with Session() as db:
            doc = db.get(KnowledgeDocument, d.id)
            if doc:
                doc.status = "processing"
                doc.chunk_count = 0
                doc.error_message = None
                # 同步重置 KB chunk_count（因为 ingest 完成后会加回去）
                kb = db.get(KnowledgeBase, doc.kb_id)
                if kb:
                    kb.chunk_count = max(0, (kb.chunk_count or 0) - (doc.chunk_count or 0))
                db.commit()
        try:
            ingest_document(d.id)
            logger.info("re-ingested: %s (%s)", d.id, d.filename)
        except Exception as e:  # noqa: BLE001
            logger.error("re-ingest %s failed: %s", d.id, e)
            with Session() as db:
                doc = db.get(KnowledgeDocument, d.id)
                if doc:
                    doc.status = "failed"
                    doc.error_message = f"v1.2 re-ingest failed: {str(e)[:500]}"
                    db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动期：建表 + 预热 Embedding/Milvus + 数据迁移。"""
    logger.info("=== TestGenAI backend starting ===")
    init_db()
    try:
        _run_schema_migrations()
        _run_data_migrations()
    except Exception as e:  # noqa: BLE001
        logger.exception("Schema migration failed: %s", e)
    try:
        # 预热：触发单例创建
        get_embedding_client()
        get_milvus_store()
        _run_milvus_migration()
    except (EmbeddingError, MilvusError) as e:
        logger.error("Startup dependency error: %s", e)
    # 启动定时任务调度器
    from app.services.scheduler import start_scheduler
    start_scheduler()
    yield
    logger.info("=== TestGenAI backend shutting down ===")
    from app.services.scheduler import stop_scheduler
    stop_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="TestGenAI",
        version="1.1.0",
        description="AI 智能测试用例生成平台 — 知识库 RAG 版",
        lifespan=lifespan,
    )

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 路由
    app.include_router(health_router.router)
    app.include_router(knowledge_bases_router.router)
    app.include_router(knowledge_router.router)
    app.include_router(chat_router.router)
    app.include_router(export_router.router)
    app.include_router(git_repos_router.router)

    # ---- 统一错误处理 ----

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or f"req_{uuid.uuid4().hex[:10]}"
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response

    @app.exception_handler(HTTPException)
    async def http_exc_handler(request: Request, exc: HTTPException):
        rid = getattr(request.state, "request_id", None)
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            payload = {**detail, "request_id": rid}
        else:
            payload = {
                "code": _http_to_code(exc.status_code),
                "message": str(detail),
                "request_id": rid,
            }
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(RequestValidationError)
    async def validation_exc_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "code": "VALIDATION_ERROR",
                "message": "参数校验失败",
                "errors": exc.errors(),
                "request_id": getattr(request.state, "request_id", None),
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exc_handler(request: Request, exc: Exception):
        rid = getattr(request.state, "request_id", None)
        logger.exception("unhandled error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "code": "INTERNAL_ERROR",
                "message": "服务端内部错误",
                "request_id": rid,
            },
        )

    @app.get("/")
    def root() -> dict[str, Any]:
        return {
            "name": "TestGenAI",
            "version": "1.1.0",
            "docs": "/docs",
            "health": "/api/health",
        }

    return app


def _http_to_code(status_code: int) -> str:
    return {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        413: "PAYLOAD_TOO_LARGE",
        415: "UNSUPPORTED_MEDIA_TYPE",
        422: "VALIDATION_ERROR",
        500: "INTERNAL_ERROR",
        503: "UPSTREAM_UNAVAILABLE",
    }.get(status_code, f"HTTP_{status_code}")


app = create_app()
