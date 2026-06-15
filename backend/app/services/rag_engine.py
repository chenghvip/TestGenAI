"""知识库入库引擎（按 spec §3.2.1）。

`ingest_document(doc_id)` 完整流水线：
1. 读取 SQLite 中的文档记录
2. 调用 document_parser 解析为纯文本
3. 调用 text_splitter 分块
4. 批量调用 EmbeddingClient
5. 批量写入 Milvus
6. 回写 SQLite 状态：ready / failed
"""
from __future__ import annotations

import logging
from typing import List

from app.config import get_settings
from app.db.database import session_scope
from app.db.models import (
    DOC_STATUS_FAILED,
    DOC_STATUS_PROCESSING,
    DOC_STATUS_READY,
    KnowledgeBase,
    KnowledgeDocument,
)
from app.services.document_parser import ParseError, detect_file_type, parse_document
from app.services.embedding_client import EmbeddingError, get_embedding_client
from app.services.milvus_client import MilvusError, get_milvus_store
from app.services.text_splitter import TextSplitter, TwoStageSplitter

logger = logging.getLogger(__name__)


def _batch(seq: List, size: int):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def ingest_document(doc_id: str) -> int:
    """入库指定 doc_id 的文档。返回成功写入 Milvus 的 chunk 数。

    异常会写入 `error_message` 字段，状态置为 failed。
    """
    settings = get_settings()
    embedder = get_embedding_client()
    store = get_milvus_store()

    # 1) 读取记录
    with session_scope() as db:
        doc = db.get(KnowledgeDocument, doc_id)
        if not doc:
            raise ValueError(f"doc_id 不存在: {doc_id}")
        if doc.status == DOC_STATUS_READY:
            logger.info("doc %s already ready, skip", doc_id)
            return doc.chunk_count
        filename = doc.filename
        file_path = doc.file_path
        file_type = doc.file_type
        kb_id = doc.kb_id
        # 本次上传指定的切片参数；0 表示用 settings 全局默认
        eff_chunk_size = doc.chunk_size or settings.CHUNK_SIZE
        eff_chunk_overlap = doc.chunk_overlap or settings.CHUNK_OVERLAP
        # 标记为 processing
        doc.status = DOC_STATUS_PROCESSING
        doc.error_message = None

    try:
        # 2) 解析
        logger.info("[ingest %s] parse start: %s", doc_id, filename)
        text = parse_document(file_path, file_type)
        logger.info("[ingest %s] parsed: %d chars", doc_id, len(text))

        # 3) 分块（优先使用 doc 自身的切片参数，否则 settings）
        eff_child_size = doc.child_chunk_size or settings.CHILD_CHUNK_SIZE
        eff_child_overlap = doc.child_chunk_overlap or settings.CHILD_CHUNK_OVERLAP

        use_two_stage = eff_child_size > 0

        if use_two_stage:
            # 两级切片：Parent → Child，嵌入子块、保存父块为上下文
            splitter = TwoStageSplitter(
                parent_size=eff_chunk_size,
                parent_overlap=eff_chunk_overlap,
                child_size=eff_child_size,
                child_overlap=eff_child_overlap,
            )
            chunks, parent_texts = splitter.flatten(text)
            logger.info(
                "[ingest %s] two-stage split: %d children (parent=%d/%d, child=%d/%d, kb=%s)",
                doc_id, len(chunks), eff_chunk_size, eff_chunk_overlap,
                eff_child_size, eff_child_overlap, kb_id,
            )
        else:
            # 单级切片（向后兼容）
            splitter = TextSplitter(
                chunk_size=eff_chunk_size, chunk_overlap=eff_chunk_overlap
            )
            chunks = splitter.split(text)
            parent_texts = chunks  # 单级时 parent = child 自身
            logger.info(
                "[ingest %s] single-stage split: %d chunks (size=%d, overlap=%d, kb=%s)",
                doc_id, len(chunks), eff_chunk_size, eff_chunk_overlap, kb_id,
            )

        if not chunks:
            raise ParseError("分块结果为空")

        # 4) Embedding（按 batch 16 调用，避免长列表）
        vectors: List[List[float]] = []
        for batch in _batch(chunks, 16):
            vectors.extend(embedder.embed(batch))
        if len(vectors) != len(chunks):
            raise EmbeddingError(
                f"vector count mismatch: {len(vectors)} vs {len(chunks)}"
            )
        logger.info("[ingest %s] embedded %d vectors (dim=%d)",
                    doc_id, len(vectors), embedder.dim)

        # 5) 写入 Milvus（Child 嵌入，Parent 文本放入 metadata）
        store.delete_by_doc_id(doc_id)
        store.insert_chunks(
            doc_id=doc_id,
            chunks=chunks,
            embeddings=vectors,
            filename=filename,
            file_type=file_type,
            kb_id=kb_id,
            parent_texts=parent_texts if use_two_stage else None,
        )

        # 6) 回写状态
        with session_scope() as db:
            doc = db.get(KnowledgeDocument, doc_id)
            if doc:
                doc.status = DOC_STATUS_READY
                doc.chunk_count = len(chunks)
                kb = db.get(KnowledgeBase, doc.kb_id)
                if kb is not None:
                    kb.chunk_count = (kb.chunk_count or 0) + len(chunks)
        logger.info("[ingest %s] DONE: %d chunks (two_stage=%s)", doc_id, len(chunks), use_two_stage)
        return len(chunks)

    except (ParseError, EmbeddingError, MilvusError, ValueError) as e:
        logger.exception("[ingest %s] failed: %s", doc_id, e)
        with session_scope() as db:
            doc = db.get(KnowledgeDocument, doc_id)
            if doc:
                doc.status = DOC_STATUS_FAILED
                doc.error_message = str(e)[:1000]
        raise
    except Exception as e:  # noqa: BLE001
        logger.exception("[ingest %s] unexpected error", doc_id)
        with session_scope() as db:
            doc = db.get(KnowledgeDocument, doc_id)
            if doc:
                doc.status = DOC_STATUS_FAILED
                doc.error_message = f"unexpected: {str(e)[:500]}"
        raise


__all__ = ["ingest_document", "detect_file_type", "ParseError"]
