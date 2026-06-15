"""Milvus 客户端封装（按 spec §5.3.3 Collection: knowledge_chunks）。

字段：
- id        INT64 (auto) 主键
- doc_id    VARCHAR(64)  关联 knowledge_documents.id
- chunk_idx INT64        当前文档内分块序号
- text      VARCHAR(8192) 分块原文
- embedding FLOAT_VECTOR 向量（dim 由 EMBEDDING_DIM 决定）
- metadata  JSON         {"filename": "...", "file_type": "..."}

索引：HNSW（metric=COSINE），小数据量下 IVF_FLAT 也可，这里用 HNSW 默认。
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any, Dict, List, Optional

from pymilvus import (
    MilvusClient,
    DataType,
    connections,
    utility,
)

from app.config import get_settings

logger = logging.getLogger(__name__)


class MilvusError(RuntimeError):
    """Milvus 操作失败。"""


class MilvusStore:
    """knowledge_chunks Collection 封装。"""

    def __init__(
        self,
        host: str,
        port: str,
        user: str,
        password: str,
        db_name: str,
        collection: str,
        dim: int,
    ) -> None:
        self._host = host
        self._port = port
        self._user = user
        self._password = password
        self._db_name = db_name
        self._collection = collection
        self._dim = dim
        self._client: Optional[MilvusClient] = None

    # ---------- 连接管理 ----------

    def connect(self, timeout: int = 10) -> None:
        """建立 Milvus 连接。"""
        uri = f"http://{self._host}:{self._port}"
        # 2.x SDK: MilvusClient 直接接 uri
        kwargs: Dict[str, Any] = {"uri": uri, "db_name": self._db_name, "timeout": timeout}
        if self._user:
            kwargs["user"] = self._user
            kwargs["password"] = self._password
        try:
            self._client = MilvusClient(**kwargs)
            logger.info("Milvus connected: %s, db=%s", uri, self._db_name)
        except Exception as e:
            raise MilvusError(f"Milvus connect failed: {e}") from e

    def disconnect(self) -> None:
        try:
            if self._client is not None:
                self._client.close()
        except Exception:  # noqa: BLE001
            pass
        self._client = None

    def _ensure_connected(self) -> None:
        """首次使用时自动连接。"""
        if self._client is None:
            self.connect()

    @property
    def client(self) -> MilvusClient:
        self._ensure_connected()
        return self._client

    # ---------- Collection 管理 ----------

    def ensure_collection(self) -> None:
        """若 collection 不存在则创建。"""
        c = self.client
        if c.has_collection(self._collection):
            return
        schema = c.create_schema(auto_id=True, enable_dynamic_field=False)
        schema.add_field("id", DataType.INT64, is_primary=True)
        schema.add_field("doc_id", DataType.VARCHAR, max_length=64)
        schema.add_field("kb_id", DataType.VARCHAR, max_length=64)  # v1.2 新增
        schema.add_field("chunk_idx", DataType.INT64)
        schema.add_field("text", DataType.VARCHAR, max_length=8192)
        schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=self._dim)
        schema.add_field("metadata", DataType.JSON)

        index_params = c.prepare_index_params()
        index_params.add_index(
            field_name="embedding",
            index_type="HNSW",
            metric_type="COSINE",
            params={"M": 16, "efConstruction": 200},
        )
        c.create_collection(
            collection_name=self._collection,
            schema=schema,
            index_params=index_params,
        )
        logger.info("Created Milvus collection: %s (dim=%d)", self._collection, self._dim)

    def has_kb_id_field(self) -> bool:
        """检查当前 collection 是否带 kb_id 字段（用于 v1.2 schema 迁移判断）。"""
        if not self.has_collection():
            return False
        try:
            info = self.client.describe_collection(self._collection)
            fields = info.get("fields", []) if isinstance(info, dict) else []
            return any(f.get("name") == "kb_id" for f in fields)
        except Exception as e:  # noqa: BLE001
            logger.warning("describe_collection failed: %s", e)
            return False

    def drop_collection(self) -> None:
        if self.client.has_collection(self._collection):
            self.client.drop_collection(self._collection)
            logger.warning("Dropped collection: %s", self._collection)

    def has_collection(self) -> bool:
        return self.client.has_collection(self._collection)

    def count(self) -> int:
        if not self.has_collection():
            return 0
        return self.client.get_collection_stats(self._collection).get("row_count", 0)

    # ---------- 写入 ----------

    def insert_chunks(
        self,
        doc_id: str,
        chunks: List[str],
        embeddings: List[List[float]],
        filename: str,
        file_type: str,
        kb_id: str = "",
        parent_texts: Optional[List[str]] = None,
    ) -> List[int]:
        """插入一个文档的所有分块，返回主键 id 列表。

        Args:
            parent_texts: 两级切片时，每个 child 对应的 parent 文本（等长）。
                          None 表示单级切片，parent = child 自身。
        """
        if not chunks:
            return []
        if len(chunks) != len(embeddings):
            raise MilvusError(
                f"chunks/embeddings length mismatch: {len(chunks)} vs {len(embeddings)}"
            )
        if parent_texts is not None and len(parent_texts) != len(chunks):
            raise MilvusError(
                f"chunks/parent_texts length mismatch: {len(chunks)} vs {len(parent_texts)}"
            )
        rows: List[Dict[str, Any]] = []
        for idx, (text, emb) in enumerate(zip(chunks, embeddings)):
            parent = (parent_texts[idx] if parent_texts else text)[:8192]
            meta: Dict[str, Any] = {
                "filename": filename,
                "file_type": file_type,
                "kb_id": kb_id,
            }
            if parent_texts is not None:
                meta["parent_text"] = parent
            rows.append({
                "doc_id": doc_id,
                "kb_id": kb_id,
                "chunk_idx": idx,
                "text": text[:8192],  # 防御性截断
                "embedding": emb,
                "metadata": meta,
            })
        result = self.client.insert(
            collection_name=self._collection,
            data=rows,
        )
        # 2.x 返回 InsertResult，含 primary_key
        ids: List[int] = []
        if hasattr(result, "primary_key"):
            pk_data = result.primary_key
            if hasattr(pk_data, "ids"):
                ids = [int(i) for i in pk_data.ids]
            else:
                ids = [int(i) for i in pk_data]  # type: ignore[arg-type]
        elif isinstance(result, dict):
            ids = [int(i) for i in result.get("ids", [])]
        logger.info("Inserted %d chunks for doc_id=%s", len(rows), doc_id)
        # 立即 flush 让搜索可见
        try:
            self.client.flush(self._collection)
        except Exception:  # noqa: BLE001
            pass
        return ids

    def delete_by_doc_id(self, doc_id: str) -> int:
        """按 doc_id 删除该文档的所有 chunk，返回受影响行数。"""
        if not self.has_collection():
            return 0
        result = self.client.delete(
            collection_name=self._collection,
            filter=f'doc_id == "{doc_id}"',
        )
        try:
            self.client.flush(self._collection)
        except Exception:  # noqa: BLE001
            pass
        # 2.x 返回 dict，含 delete_count
        if isinstance(result, dict):
            return int(result.get("delete_count", 0))
        return 0

    # ---------- 检索 ----------

    def search(
        self,
        query_vector: List[float],
        top_k: int = 5,
        score_threshold: float = 0.0,
        doc_id: Optional[str] = None,
        kb_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """相似度检索。返回 [{chunk_id, doc_id, kb_id, chunk_idx, text, score, metadata}, ...]

        过滤条件（AND 关系）：
        - doc_id: 限定到单个文档
        - kb_ids: 限定到一组知识库（None/[]=不限）
        """
        if not self.has_collection():
            return []
        flts: List[str] = []
        if doc_id:
            flts.append(f'doc_id == "{doc_id}"')
        if kb_ids:
            kb_list = ", ".join(f'"{k}"' for k in kb_ids)
            flts.append(f"kb_id in [{kb_list}]")
        flt = " and ".join(flts) if flts else ""
        results = self.client.search(
            collection_name=self._collection,
            data=[query_vector],
            anns_field="embedding",
            search_params={"metric_type": "COSINE", "params": {"ef": 64}},
            limit=top_k,
            filter=flt or None,
            output_fields=["doc_id", "kb_id", "chunk_idx", "text", "metadata"],
        )
        if not results or not results[0]:
            return []
        out: List[Dict[str, Any]] = []
        for hit in results[0]:
            score = float(hit.get("distance", 0.0))
            if score < score_threshold:
                continue
            entity = hit.get("entity", {}) or {}
            meta = entity.get("metadata", {})
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except Exception:  # noqa: BLE001
                    meta = {"raw": meta}
            out.append({
                "chunk_id": int(hit.get("id", 0)),
                "doc_id": entity.get("doc_id", ""),
                "kb_id": entity.get("kb_id", "") or (meta.get("kb_id", "") if isinstance(meta, dict) else ""),
                "chunk_idx": int(entity.get("chunk_idx", 0)),
                "text": entity.get("text", ""),
                "score": score,
                "metadata": meta,
            })
        return out


@lru_cache(maxsize=1)
def get_milvus_store() -> MilvusStore:
    """全局单例（延迟连接）。"""
    s = get_settings()
    store = MilvusStore(
        host=s.MILVUS_HOST,
        port=s.MILVUS_PORT,
        user=s.MILVUS_USER,
        password=s.MILVUS_PASSWORD,
        db_name=s.MILVUS_DB_NAME,
        collection=s.MILVUS_COLLECTION,
        dim=s.EMBEDDING_DIM,
    )
    # 不再在获取单例时立即连接，首次使用时才连接
    return store
