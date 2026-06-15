"""/api/knowledge/* 知识库接口（按 spec §5.2.5）。

v1.2 变更：
- POST /upload 新增可选 form 字段：kb_id / chunk_size / chunk_overlap
- GET  /list 新增可选 query：kb_id
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.knowledge_bases import doc_to_item  # 复用转换逻辑
from app.api.schemas import (
    KnowledgeDetailResponse,
    KnowledgeDocItem,
    KnowledgeListResponse,
    KnowledgeSearchHit,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    KnowledgeUploadResponse,
)
from app.config import get_settings
from app.db.database import get_db
from app.db.models import (
    DEFAULT_KB_ID,
    DOC_STATUS_FAILED,
    DOC_STATUS_PROCESSING,
    KnowledgeBase,
    KnowledgeDocument,
)
from app.services.document_parser import ParseError, detect_file_type
from app.services.embedding_client import EmbeddingError, get_embedding_client
from app.services.milvus_client import MilvusError, get_milvus_store
from app.services.rag_engine import ingest_document
from app.services.reranker_client import RerankerError, get_reranker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


# chunk_size/overlap 允许范围（与 text_splitter 的递归行为保持合理）
CHUNK_SIZE_MIN = 100
CHUNK_SIZE_MAX = 4000
CHUNK_OVERLAP_MAX_RATIO = 0.5  # overlap <= chunk_size * 0.5


def _gen_doc_id() -> str:
    return f"kb_{datetime.utcnow().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}"


# 保留旧名以兼容测试代码（如 tests/test_upload.py 中不会用到，但保持模块表面稳定）
def _doc_to_item(d: KnowledgeDocument) -> KnowledgeDocItem:
    return doc_to_item(d)


def _resolve_kb_id(db: Session, kb_id: Optional[str]) -> str:
    """解析上传目标 KB：None → 默认 KB；非 None → 校验存在性。"""
    if not kb_id:
        return DEFAULT_KB_ID
    kb = db.get(KnowledgeBase, kb_id)
    if not kb:
        raise HTTPException(
            status_code=404,
            detail={"code": "KB_NOT_FOUND", "message": f"知识库 '{kb_id}' 不存在"},
        )
    return kb.id


# 两级切片 sub-chunk 允许范围
CHILD_CHUNK_SIZE_MIN = 50
CHILD_CHUNK_SIZE_MAX = 2000


def _validate_chunk_params(
    chunk_size: Optional[int],
    chunk_overlap: Optional[int],
    child_chunk_size: Optional[int] = None,
    child_chunk_overlap: Optional[int] = None,
) -> tuple[int, int, int, int]:
    """校验切片参数并返回 (eff_size, eff_overlap, eff_child_size, eff_child_overlap)。

    规则：
    - chunk_size / overlap: 同前
    - child_chunk_size: None 或 0 → 禁用两级切片；否则 [50, 2000]
    - child_chunk_overlap: [0, child_chunk_size)
    """
    size = chunk_size or 0
    overlap = chunk_overlap or 0
    if size < 0 or (chunk_size is not None and size < CHUNK_SIZE_MIN):
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHUNK_SIZE_INVALID", "message": f"chunk_size 必须在 [{CHUNK_SIZE_MIN}, {CHUNK_SIZE_MAX}] 范围"},
        )
    if size > CHUNK_SIZE_MAX:
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHUNK_SIZE_INVALID", "message": f"chunk_size 必须在 [{CHUNK_SIZE_MIN}, {CHUNK_SIZE_MAX}] 范围"},
        )
    if overlap < 0 or (chunk_overlap is not None and overlap < 0):
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHUNK_OVERLAP_INVALID", "message": "chunk_overlap 不能为负"},
        )
    if size > 0 and overlap >= size:
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHUNK_OVERLAP_INVALID", "message": "chunk_overlap 必须小于 chunk_size"},
        )

    child_size = child_chunk_size or 0
    child_overlap = child_chunk_overlap or 0
    if child_size < 0:
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHILD_SIZE_INVALID", "message": "child_chunk_size 不能为负"},
        )
    if child_size > 0 and child_size < CHILD_CHUNK_SIZE_MIN:
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHILD_SIZE_INVALID", "message": f"child_chunk_size 至少 {CHILD_CHUNK_SIZE_MIN}（启用两级切片），或填 0 禁用"},
        )
    if child_size > CHILD_CHUNK_SIZE_MAX:
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHILD_SIZE_INVALID", "message": f"child_chunk_size 不能超过 {CHILD_CHUNK_SIZE_MAX}"},
        )
    if child_size > 0 and child_overlap >= child_size:
        raise HTTPException(
            status_code=422,
            detail={"code": "KB_CHILD_OVERLAP_INVALID", "message": "child_chunk_overlap 必须小于 child_chunk_size"},
        )

    return size, overlap, child_size, child_overlap


@router.post("/upload", response_model=KnowledgeUploadResponse, status_code=200)
async def upload(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    kb_id: Optional[str] = Form(default=None, description="目标知识库 ID；缺省 → 默认知识库"),
    chunk_size: Optional[int] = Form(default=None, ge=0, description="父切片大小（字符数）；缺省 → 使用全局默认"),
    chunk_overlap: Optional[int] = Form(default=None, ge=0, description="父切片重叠（字符数）；缺省 → 使用全局默认"),
    child_chunk_size: Optional[int] = Form(default=None, ge=0, description="子切片大小（字符数）；填 0 禁用两级切片"),
    child_chunk_overlap: Optional[int] = Form(default=None, ge=0, description="子切片重叠（字符数）"),
    db: Session = Depends(get_db),
) -> KnowledgeUploadResponse:
    """上传文档，触发后台分块 + Embedding + 落 Milvus。

    支持两级切片（v1.3）：
    - chunk_size / chunk_overlap: 第一级 Parent 切片参数
    - child_chunk_size / child_chunk_overlap: 第二级 Child 切片参数（填 0 禁用两级切片）
    """
    settings = get_settings()

    if not file.filename:
        raise HTTPException(status_code=400, detail={"code": "KB_NO_FILENAME", "message": "未提供文件名"})

    # 解析目标 KB
    target_kb_id = _resolve_kb_id(db, kb_id)

    # 校验切片参数（含两级切片）
    eff_size, eff_overlap, eff_child_size, eff_child_overlap = _validate_chunk_params(
        chunk_size, chunk_overlap, child_chunk_size, child_chunk_overlap,
    )

    # 类型白名单
    try:
        file_type = detect_file_type(file.filename)
    except ParseError as e:
        raise HTTPException(
            status_code=415,
            detail={"code": "KB_FILE_TYPE", "message": str(e)},
        )

    # 读入内存并校验大小
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > settings.UPLOAD_MAX_SIZE_MB:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "KB_FILE_TOO_LARGE",
                "message": f"文件 {size_mb:.2f}MB 超过限制 {settings.UPLOAD_MAX_SIZE_MB}MB",
            },
        )

    # 保存到本地
    doc_id = _gen_doc_id()
    safe_name = Path(file.filename).name
    saved_path = settings.upload_abs_dir / f"{doc_id}_{safe_name}"
    saved_path.write_bytes(content)

    # 入库 SQLite（processing）
    doc = KnowledgeDocument(
        id=doc_id,
        kb_id=target_kb_id,
        filename=safe_name,
        file_type=file_type,
        file_size=len(content),
        file_path=str(saved_path),
        status=DOC_STATUS_PROCESSING,
        chunk_count=0,
        chunk_size=eff_size,
        chunk_overlap=eff_overlap,
        child_chunk_size=eff_child_size,
        child_chunk_overlap=eff_child_overlap,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    # 维护 KB 冗余计数
    kb = db.get(KnowledgeBase, target_kb_id)
    if kb is not None:
        kb.doc_count = (kb.doc_count or 0) + 1
        db.commit()

    # 异步执行入库流水线
    background.add_task(_safe_ingest, doc_id)

    return KnowledgeUploadResponse(
        doc_id=doc.id,
        kb_id=doc.kb_id,
        filename=doc.filename,
        file_type=doc.file_type,
        file_size=doc.file_size,
        chunk_size=doc.chunk_size,
        chunk_overlap=doc.chunk_overlap,
        child_chunk_size=doc.child_chunk_size,
        child_chunk_overlap=doc.child_chunk_overlap,
        status=doc.status,
        created_at=doc.created_at,
    )


def _safe_ingest(doc_id: str) -> None:
    """后台任务：捕获异常避免静默失败。"""
    try:
        ingest_document(doc_id)
    except Exception as e:  # noqa: BLE001
        logger.error("ingest %s failed: %s", doc_id, e)


@router.post("/{doc_id}/retry", response_model=KnowledgeUploadResponse)
async def retry_doc(
    doc_id: str,
    background: BackgroundTasks,
    file: Optional[UploadFile] = File(default=None, description="可选：覆盖原文件"),
    chunk_size: Optional[int] = Form(default=None, ge=0, description="可选：覆盖父切片大小"),
    chunk_overlap: Optional[int] = Form(default=None, ge=0, description="可选：覆盖父切片重叠"),
    child_chunk_size: Optional[int] = Form(default=None, ge=0, description="可选：覆盖子切片大小"),
    child_chunk_overlap: Optional[int] = Form(default=None, ge=0, description="可选：覆盖子切片重叠"),
    db: Session = Depends(get_db),
) -> KnowledgeUploadResponse:
    """重试 failed 文档。

    - 仅 status=failed 的文档可重试（保护 ready / processing 中的文档）
    - 可选上传新文件覆盖原 file_path（用于"文件本身有问题要换"场景）
    - 可选更新切片参数
    - 重置 status=processing、error_message=None、chunk_count=0
    - 异步跑 ingest_document
    """
    doc = db.get(KnowledgeDocument, doc_id)
    if not doc:
        raise HTTPException(
            status_code=404,
            detail={"code": "DOC_NOT_FOUND", "message": f"doc {doc_id} 不存在"},
        )
    if doc.status != DOC_STATUS_FAILED:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DOC_NOT_FAILED",
                "message": f"doc 当前 status={doc.status}，仅 failed 状态可重试",
            },
        )

    settings = get_settings()

    # 1) 可选更新切片参数
    has_parent_change = chunk_size is not None or chunk_overlap is not None
    has_child_change = child_chunk_size is not None or child_chunk_overlap is not None
    if has_parent_change or has_child_change:
        eff_size, eff_overlap, eff_child_size, eff_child_overlap = _validate_chunk_params(
            chunk_size, chunk_overlap, child_chunk_size, child_chunk_overlap,
        )
        if chunk_size is not None:
            doc.chunk_size = eff_size
        if chunk_overlap is not None:
            doc.chunk_overlap = eff_overlap
        if child_chunk_size is not None:
            doc.child_chunk_size = eff_child_size
        if child_chunk_overlap is not None:
            doc.child_chunk_overlap = eff_child_overlap

    # 2) 可选覆盖文件
    if file and file.filename:
        try:
            new_type = detect_file_type(file.filename)
        except ParseError as e:
            raise HTTPException(
                status_code=415,
                detail={"code": "KB_FILE_TYPE", "message": str(e)},
            )
        content = await file.read()
        size_mb = len(content) / (1024 * 1024)
        if size_mb > settings.UPLOAD_MAX_SIZE_MB:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "KB_FILE_TOO_LARGE",
                    "message": f"文件 {size_mb:.2f}MB 超过限制 {settings.UPLOAD_MAX_SIZE_MB}MB",
                },
            )
        safe_name = Path(file.filename).name
        new_path = settings.upload_abs_dir / f"{doc.id}_{safe_name}"
        new_path.write_bytes(content)
        # 删旧文件（best-effort）
        try:
            Path(doc.file_path).unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass
        doc.filename = safe_name
        doc.file_type = new_type
        doc.file_size = len(content)
        doc.file_path = str(new_path)

    # 3) 重置状态
    doc.status = DOC_STATUS_PROCESSING
    doc.error_message = None
    doc.chunk_count = 0
    db.commit()
    db.refresh(doc)

    # 4) 异步重跑 ingest
    background.add_task(_safe_ingest, doc.id)
    logger.info("retry doc %s (file_changed=%s)", doc.id, bool(file and file.filename))

    return KnowledgeUploadResponse(
        doc_id=doc.id,
        kb_id=doc.kb_id,
        filename=doc.filename,
        file_type=doc.file_type,
        file_size=doc.file_size,
        chunk_size=doc.chunk_size,
        chunk_overlap=doc.chunk_overlap,
        child_chunk_size=doc.child_chunk_size,
        child_chunk_overlap=doc.child_chunk_overlap,
        status=doc.status,
        created_at=doc.created_at,
    )


@router.get("/list", response_model=KnowledgeListResponse)
def list_docs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None, description="processing|ready|failed"),
    keyword: str | None = Query(None, description="按文件名模糊匹配"),
    kb_id: str | None = Query(None, description="按知识库过滤"),
    db: Session = Depends(get_db),
) -> KnowledgeListResponse:
    stmt = select(KnowledgeDocument)
    if status:
        stmt = stmt.where(KnowledgeDocument.status == status)
    if keyword:
        stmt = stmt.where(KnowledgeDocument.filename.contains(keyword))
    if kb_id:
        stmt = stmt.where(KnowledgeDocument.kb_id == kb_id)
    total = len(db.execute(stmt).scalars().all())
    stmt = stmt.order_by(KnowledgeDocument.created_at.desc())
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    items = [_doc_to_item(d) for d in db.execute(stmt).scalars().all()]
    return KnowledgeListResponse(total=total, items=items)


@router.get("/{doc_id}", response_model=KnowledgeDetailResponse)
def get_doc(doc_id: str, db: Session = Depends(get_db)) -> KnowledgeDetailResponse:
    doc = db.get(KnowledgeDocument, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail={"code": "KB_NOT_FOUND", "message": f"doc {doc_id} 不存在"})

    # 原文前 500 字
    text_preview = ""
    chunks_preview: List[dict] = []
    try:
        from app.services.document_parser import parse_document
        text = parse_document(doc.file_path, doc.file_type)
        text_preview = text[:500]
    except Exception as e:  # noqa: BLE001
        text_preview = f"[解析失败: {e}]"

    # 摘要：取 Milvus 中该 doc 的前 3 个 chunk
    if doc.status == "ready":
        try:
            store = get_milvus_store()
            # 取一个随机向量搜太慢；直接 query 取前 3 条
            rows = store.client.query(
                collection_name=store._collection,  # type: ignore[attr-defined]
                filter=f'doc_id == "{doc_id}"',
                output_fields=["chunk_idx", "text"],
                limit=3,
            )
            for r in rows:
                chunks_preview.append({
                    "chunk_idx": r.get("chunk_idx"),
                    "text": (r.get("text") or "")[:200],
                })
            chunks_preview.sort(key=lambda x: x.get("chunk_idx") or 0)
        except Exception as e:  # noqa: BLE001
            logger.warning("query chunks failed: %s", e)

    return KnowledgeDetailResponse(
        doc_id=doc.id,
        kb_id=doc.kb_id,
        filename=doc.filename,
        file_type=doc.file_type,
        file_size=doc.file_size,
        chunk_count=doc.chunk_count,
        chunk_size=doc.chunk_size,
        chunk_overlap=doc.chunk_overlap,
        status=doc.status,
        error_message=doc.error_message,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        text_preview=text_preview,
        chunks_preview=chunks_preview,
    )


@router.delete("/{doc_id}")
def delete_doc(doc_id: str, db: Session = Depends(get_db)) -> dict:
    doc = db.get(KnowledgeDocument, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail={"code": "KB_NOT_FOUND", "message": f"doc {doc_id} 不存在"})

    # 维护 KB 计数
    kb = db.get(KnowledgeBase, doc.kb_id)
    milvus_removed = 0
    removed_chunks = doc.chunk_count or 0

    # 删 Milvus
    try:
        store = get_milvus_store()
        milvus_removed = store.delete_by_doc_id(doc_id)
    except MilvusError as e:
        raise HTTPException(
            status_code=503,
            detail={"code": "KB_MILVUS_UNAVAILABLE", "message": str(e)},
        )

    # 删 SQLite
    db.delete(doc)
    if kb is not None:
        kb.doc_count = max(0, (kb.doc_count or 0) - 1)
        kb.chunk_count = max(0, (kb.chunk_count or 0) - removed_chunks)
    db.commit()

    # 删本地文件（best-effort）
    try:
        Path(doc.file_path).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass

    return {"deleted": True, "milvus_chunks_removed": milvus_removed, "doc_id": doc_id}


@router.post("/search", response_model=KnowledgeSearchResponse)
def search(req: KnowledgeSearchRequest) -> KnowledgeSearchResponse:
    """试检索（按 spec §5.2.5 POST /api/knowledge/search）。

    若启用了 Reranker（RERANKER_BASE_URL 已配置），会自动执行：
    1. 从 Milvus 召回更多候选（RERANKER_CANDIDATE_COUNT）
    2. 交叉编码器重排序
    3. 按 reranker 分数降序返回最终结果
    """
    try:
        embedder = get_embedding_client()
        store = get_milvus_store()
    except (EmbeddingError, MilvusError) as e:
        raise HTTPException(
            status_code=503,
            detail={"code": "RAG_UNAVAILABLE", "message": str(e)},
        )

    try:
        qvec = embedder.embed_query(req.query)
    except EmbeddingError as e:
        raise HTTPException(
            status_code=500,
            detail={"code": "KB_EMBEDDING_FAILED", "message": str(e)},
        )

    settings = get_settings()
    # Reranker 启用时召回更多候选
    candidate_k = settings.RERANKER_CANDIDATE_COUNT if settings.use_reranker else req.top_k
    hits = store.search(
        query_vector=qvec,
        top_k=candidate_k,
        score_threshold=settings.MILVUS_SCORE_THRESHOLD,
        doc_id=req.doc_id,
    )

    # Reranker 重排序
    reranker = get_reranker()
    if reranker and len(hits) > 0:
        try:
            hits = reranker.rerank_search_hits(
                query=req.query,
                hits=hits,
                top_k=req.top_k,
                score_threshold=settings.RERANKER_SCORE_THRESHOLD,
            )
        except RerankerError as e:
            logger.warning("reranker search failed, using Milvus raw results: %s", e)
            hits = hits[:req.top_k]
    else:
        hits = hits[:req.top_k]

    return KnowledgeSearchResponse(
        matches=[
            KnowledgeSearchHit(
                chunk_id=h["chunk_id"],
                doc_id=h["doc_id"],
                filename=(h.get("metadata") or {}).get("filename", ""),
                chunk_idx=h["chunk_idx"],
                text=h["text"],
                score=round(h["score"], 4),
            )
            for h in hits
        ]
    )
