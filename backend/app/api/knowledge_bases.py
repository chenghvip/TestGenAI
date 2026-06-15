"""/api/knowledge-bases/* 知识库 CRUD 接口。

设计要点：
- 一个 KB 是一组文档的逻辑容器；删除 KB 可级联删下属文档（force=true）。
- 默认 KB（id=kb_default）不可删除，作为前端未指定 KB 时的兜底。
- 名称全局唯一（大小写不敏感）。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    KnowledgeBaseDetailResponse,
    KnowledgeBaseCreate,
    KnowledgeBaseItem,
    KnowledgeBaseListResponse,
    KnowledgeBaseUpdate,
    KnowledgeDocItem,
)
from app.db.database import get_db
from app.db.models import (
    DEFAULT_KB_ID,
    DEFAULT_KB_NAME,
    KnowledgeBase,
    KnowledgeDocument,
)
from app.services.milvus_client import MilvusError, get_milvus_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/knowledge-bases", tags=["knowledge-bases"])


# ---------- 工具 ----------

def _gen_kb_id() -> str:
    return f"kb_{datetime.utcnow().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}"


def _kb_to_item(kb: KnowledgeBase) -> KnowledgeBaseItem:
    return KnowledgeBaseItem(
        kb_id=kb.id,
        name=kb.name,
        description=kb.description,
        doc_count=kb.doc_count,
        chunk_count=kb.chunk_count,
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


def doc_to_item(d: KnowledgeDocument) -> KnowledgeDocItem:
    """doc → KnowledgeDocItem 转换（与 app.api.knowledge 共享）。"""
    return KnowledgeDocItem(
        doc_id=d.id,
        kb_id=d.kb_id,
        filename=d.filename,
        file_type=d.file_type,
        file_size=d.file_size,
        chunk_count=d.chunk_count,
        chunk_size=d.chunk_size,
        chunk_overlap=d.chunk_overlap,
        child_chunk_size=d.child_chunk_size,
        child_chunk_overlap=d.child_chunk_overlap,
        status=d.status,
        error_message=d.error_message,
        created_at=d.created_at,
        updated_at=d.updated_at,
    )


# ---------- CRUD ----------

@router.post("", response_model=KnowledgeBaseDetailResponse, status_code=201)
def create_kb(
    req: KnowledgeBaseCreate, db: Session = Depends(get_db)
) -> KnowledgeBaseDetailResponse:
    name = req.name.strip()
    if not name:
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_NAME_EMPTY", "message": "知识库名称不能为空"},
        )
    # 全局唯一（大小写不敏感）
    existing = db.execute(
        select(KnowledgeBase).where(func.lower(KnowledgeBase.name) == name.lower())
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=409,
            detail={"code": "KB_NAME_EXISTS", "message": f"知识库 '{name}' 已存在"},
        )

    kb = KnowledgeBase(
        id=_gen_kb_id(),
        name=name,
        description=req.description,
        doc_count=0,
        chunk_count=0,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)
    logger.info("created KB: %s (%s)", kb.id, kb.name)
    return _kb_to_item(kb)


@router.get("", response_model=KnowledgeBaseListResponse)
def list_kbs(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> KnowledgeBaseListResponse:
    base = select(KnowledgeBase)
    total = len(db.execute(base).scalars().all())
    stmt = base.order_by(KnowledgeBase.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    items = [_kb_to_item(k) for k in db.execute(stmt).scalars().all()]
    return KnowledgeBaseListResponse(total=total, items=items)


@router.get("/{kb_id}", response_model=KnowledgeBaseDetailResponse)
def get_kb(kb_id: str, db: Session = Depends(get_db)) -> KnowledgeBaseDetailResponse:
    kb = db.get(KnowledgeBase, kb_id)
    if not kb:
        raise HTTPException(
            status_code=404,
            detail={"code": "KB_NOT_FOUND", "message": f"知识库 '{kb_id}' 不存在"},
        )
    return _kb_to_item(kb)


@router.patch("/{kb_id}", response_model=KnowledgeBaseDetailResponse)
def update_kb(
    kb_id: str, req: KnowledgeBaseUpdate, db: Session = Depends(get_db)
) -> KnowledgeBaseDetailResponse:
    kb = db.get(KnowledgeBase, kb_id)
    if not kb:
        raise HTTPException(
            status_code=404,
            detail={"code": "KB_NOT_FOUND", "message": f"知识库 '{kb_id}' 不存在"},
        )

    if req.name is not None:
        new_name = req.name.strip()
        if not new_name:
            raise HTTPException(
                status_code=422,
                detail={"code": "KB_NAME_EMPTY", "message": "知识库名称不能为空"},
            )
        if new_name.lower() != kb.name.lower():
            clash = db.execute(
                select(KnowledgeBase).where(func.lower(KnowledgeBase.name) == new_name.lower())
            ).scalar_one_or_none()
            if clash:
                raise HTTPException(
                    status_code=409,
                    detail={"code": "KB_NAME_EXISTS", "message": f"知识库 '{new_name}' 已存在"},
                )
        kb.name = new_name

    if req.description is not None:
        kb.description = req.description

    db.commit()
    db.refresh(kb)
    logger.info("updated KB: %s", kb.id)
    return _kb_to_item(kb)


@router.delete("/{kb_id}")
def delete_kb(
    kb_id: str,
    force: bool = Query(False, description="是否级联删除知识库下的所有文档及 Milvus chunks"),
    db: Session = Depends(get_db),
) -> dict:
    kb = db.get(KnowledgeBase, kb_id)
    if not kb:
        raise HTTPException(
            status_code=404,
            detail={"code": "KB_NOT_FOUND", "message": f"知识库 '{kb_id}' 不存在"},
        )
    if kb.id == DEFAULT_KB_ID:
        raise HTTPException(
            status_code=400,
            detail={"code": "KB_DEFAULT_PROTECTED", "message": "默认知识库不可删除"},
        )

    docs = db.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.kb_id == kb_id)
    ).scalars().all()

    if docs and not force:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "KB_NOT_EMPTY",
                "message": (
                    f"知识库包含 {len(docs)} 个文档，无法删除。"
                    "请先删除文档或使用 ?force=true 级联删除。"
                ),
            },
        )

    milvus_removed = 0
    if force and docs:
        try:
            store = get_milvus_store()
        except MilvusError as e:
            raise HTTPException(
                status_code=503,
                detail={"code": "KB_MILVUS_UNAVAILABLE", "message": str(e)},
            )
        for d in docs:
            try:
                store.delete_by_doc_id(d.id)
                milvus_removed += 1
            except MilvusError as e:
                logger.warning("milvus delete failed for doc %s: %s", d.id, e)
            # 删本地文件 best-effort
            try:
                Path(d.file_path).unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass
            db.delete(d)

    db.delete(kb)
    db.commit()
    logger.info(
        "deleted KB: %s (docs=%d, milvus_chunks=%d, force=%s)",
        kb_id, len(docs), milvus_removed, force,
    )
    return {
        "deleted": True,
        "kb_id": kb_id,
        "docs_removed": len(docs) if force else 0,
        "milvus_chunks_removed": milvus_removed,
    }


@router.get("/{kb_id}/docs", response_model=List[KnowledgeDocItem])
def list_kb_docs(
    kb_id: str,
    status: str | None = Query(None, description="processing|ready|failed"),
    db: Session = Depends(get_db),
) -> List[KnowledgeDocItem]:
    """列出指定知识库下的所有文档。"""
    kb = db.get(KnowledgeBase, kb_id)
    if not kb:
        raise HTTPException(
            status_code=404,
            detail={"code": "KB_NOT_FOUND", "message": f"知识库 '{kb_id}' 不存在"},
        )
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.kb_id == kb_id)
    if status:
        stmt = stmt.where(KnowledgeDocument.status == status)
    stmt = stmt.order_by(KnowledgeDocument.created_at.desc())
    return [doc_to_item(d) for d in db.execute(stmt).scalars().all()]


# ---------- 维护（供 app 层启动时调用） ----------

def ensure_default_kb(db: Session) -> KnowledgeBase:
    """若默认知识库不存在则创建。供 main.lifespan 调用。"""
    kb = db.get(KnowledgeBase, DEFAULT_KB_ID)
    if kb:
        return kb
    kb = KnowledgeBase(
        id=DEFAULT_KB_ID,
        name=DEFAULT_KB_NAME,
        description="系统默认知识库（未指定 KB 时上传的文档归此处）",
        doc_count=0,
        chunk_count=0,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)
    logger.info("created default KB: %s", DEFAULT_KB_ID)
    return kb
