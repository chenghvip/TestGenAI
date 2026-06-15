"""Pydantic 响应模型（按 spec §5.2）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ===== 通用 =====

class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: Optional[str] = None


# ===== Knowledge Base =====

class KnowledgeBaseItem(BaseModel):
    kb_id: str
    name: str
    description: Optional[str] = None
    doc_count: int
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="知识库名称")
    description: Optional[str] = Field(default=None, max_length=500)


class KnowledgeBaseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)


class KnowledgeBaseListResponse(BaseModel):
    total: int
    items: List[KnowledgeBaseItem]


class KnowledgeBaseDetailResponse(KnowledgeBaseItem):
    pass


# ===== Knowledge Document =====

class KnowledgeDocItem(BaseModel):
    doc_id: str
    kb_id: str
    filename: str
    file_type: str
    file_size: int
    chunk_count: int
    chunk_size: int = 0
    chunk_overlap: int = 0
    child_chunk_size: int = 0
    child_chunk_overlap: int = 20
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class KnowledgeUploadResponse(BaseModel):
    doc_id: str
    kb_id: str
    filename: str
    file_type: str
    file_size: int
    chunk_size: int
    chunk_overlap: int
    child_chunk_size: int = 0
    child_chunk_overlap: int = 20
    status: str
    created_at: datetime


class KnowledgeListResponse(BaseModel):
    total: int
    items: List[KnowledgeDocItem]


class KnowledgeDetailResponse(KnowledgeDocItem):
    """详情：附原文前 500 字 + 分块摘要列表。"""
    text_preview: str = Field(default="", description="原文前 500 字")
    chunks_preview: List[Dict[str, Any]] = Field(default_factory=list)


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(5, ge=1, le=50)
    doc_id: Optional[str] = None
    kb_ids: Optional[List[str]] = None  # 限定检索的知识库范围（None=全部）


class KnowledgeSearchHit(BaseModel):
    chunk_id: int
    doc_id: str
    filename: str
    chunk_idx: int
    text: str
    score: float


class KnowledgeSearchResponse(BaseModel):
    matches: List[KnowledgeSearchHit]


# ===== Health =====

class HealthResponse(BaseModel):
    status: str
    milvus: str
    milvus_collection_rows: int
    embedding_dim: int
    db: str
