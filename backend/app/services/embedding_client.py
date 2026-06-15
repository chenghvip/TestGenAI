"""Embedding 客户端（按 spec §2.2）。

支持两种后端：
1. **远程**：OpenAI 兼容协议（`EMBEDDING_API_KEY` + `EMBEDDING_BASE_URL` 同时配置时启用）
2. **本地**：fastembed（默认 `BAAI/bge-small-zh-v1.5`，512 维，无需 API Key）

提供 `embed_documents()` / `embed_query()` 两个方法。
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import List

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    """Embedding 调用失败。"""


class EmbeddingClient:
    """Embedding 抽象接口。"""

    dim: int

    def embed(self, texts: List[str]) -> List[List[float]]:
        """批量向量化。返回与 texts 等长的向量列表。"""
        raise NotImplementedError

    def embed_query(self, text: str) -> List[float]:
        """单条向量化。"""
        return self.embed([text])[0]


class FastEmbedClient(EmbeddingClient):
    """本地 ONNX Embedding（无需 API Key，启动时下载模型）。"""

    def __init__(self, model_name: str, dim: int) -> None:
        from fastembed import TextEmbedding  # type: ignore

        logger.info("Loading fastembed model: %s (dim=%d)", model_name, dim)
        self._model = TextEmbedding(model_name=model_name)
        self.dim = dim
        logger.info("fastembed model loaded")

    def embed(self, texts: List[str]) -> List[List[float]]:
        # fastembed 接受 generator，输出 numpy；转为 list
        vectors: List[List[float]] = []
        for vec in self._model.embed(texts):
            vectors.append([float(x) for x in vec])
        return vectors


class OpenAICompatibleClient(EmbeddingClient):
    """OpenAI 兼容 Embedding HTTP 客户端。"""

    def __init__(self, api_key: str, base_url: str, model: str, dim: int, timeout: int = 60) -> None:
        if not api_key or not base_url:
            raise EmbeddingError("EMBEDDING_API_KEY 与 EMBEDDING_BASE_URL 必须同时配置")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self.dim = dim
        self._timeout = timeout
        logger.info("OpenAI-compatible Embedding: %s @ %s (model=%s, dim=%d)",
                    base_url, model, model, dim)

    def embed(self, texts: List[str]) -> List[List[float]]:
        url = f"{self._base_url}/embeddings"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload = {"model": self._model, "input": texts}
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                raise EmbeddingError(
                    f"Embedding API {resp.status_code}: {resp.text[:300]}"
                )
            data = resp.json()
        except httpx.HTTPError as e:
            raise EmbeddingError(f"Embedding HTTP error: {e}") from e
        except Exception as e:
            raise EmbeddingError(f"Embedding parse error: {e}") from e

        vectors = [item["embedding"] for item in data.get("data", [])]
        if len(vectors) != len(texts):
            raise EmbeddingError(
                f"Embedding length mismatch: got {len(vectors)} for {len(texts)} inputs"
            )
        return vectors


@lru_cache(maxsize=1)
def get_embedding_client() -> EmbeddingClient:
    """全局单例。"""
    s = get_settings()
    if s.use_remote_embedding:
        return OpenAICompatibleClient(
            api_key=s.EMBEDDING_API_KEY,
            base_url=s.EMBEDDING_BASE_URL,
            model=s.EMBEDDING_MODEL,
            dim=s.EMBEDDING_DIM,
            timeout=s.REQUEST_TIMEOUT,
        )
    return FastEmbedClient(model_name=s.EMBEDDING_MODEL, dim=s.EMBEDDING_DIM)
