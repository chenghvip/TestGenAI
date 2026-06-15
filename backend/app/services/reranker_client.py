"""Reranker 客户端（bge-reranker-v2-m3，远程 HTTP 服务）。

集成到 RAG 流水线中，在 Milvus ANN 初次召回后执行交叉编码重排序，
显著提升最终返回结果的精度（precision@k）。

API 规格（由部署方确定）:
    POST /rerank
    {
        "query": "用户查询",
        "texts": ["候选文本1", "候选文本2", ...]
    }
    → [{"index": 0, "score": 0.98}, {"index": 1, "score": 0.12}, ...]

使用方法:
    from app.services.reranker_client import get_reranker
    reranker = get_reranker()
    scores = reranker.rerank(query, texts)
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class RerankerError(RuntimeError):
    """Reranker 调用失败。"""


class RerankerClient:
    """Reranker HTTP 客户端。

    将 query + 候选文本列表发送到远程 Reranker 服务，
    返回每个候选文本的相关性分数（分数越高越相关）。
    """

    def __init__(
        self,
        base_url: str,
        model: str = "bge-reranker-v2-m3",
        timeout: int = 120,
    ) -> None:
        if not base_url:
            raise RerankerError("RERANKER_BASE_URL 未配置")
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        logger.info(
            "Reranker client: %s (model=%s, timeout=%ds)",
            self._base_url, self._model, self._timeout,
        )

    def rerank(
        self,
        query: str,
        texts: List[str],
    ) -> List[float]:
        """对 query 和候选文本列表进行重排序。

        Args:
            query: 用户原始查询。
            texts: 待排序的候选文本列表。

        Returns:
            与 texts 等长的分数列表（越高越相关）。

        Raises:
            RerankerError: API 调用失败或返回异常。
        """
        if not texts:
            return []

        url = f"{self._base_url}/rerank"
        payload: Dict[str, Any] = {
            "query": query,
            "texts": texts,
        }

        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(url, json=payload)
            if resp.status_code != 200:
                raise RerankerError(
                    f"Reranker API {resp.status_code}: {resp.text[:300]}"
                )
            data = resp.json()
        except httpx.HTTPError as e:
            raise RerankerError(f"Reranker HTTP error: {e}") from e
        except Exception as e:
            raise RerankerError(f"Reranker parse error: {e}") from e

        # 解析响应: [{"index": 0, "score": 0.98}, ...]
        if not isinstance(data, list):
            raise RerankerError(
                f"Reranker 返回格式异常: 期望 list, 得到 {type(data).__name__}"
            )

        # 按 index 映射分数
        scores: List[Optional[float]] = [None] * len(texts)
        for item in data:
            idx = item.get("index")
            score = item.get("score")
            if idx is not None and 0 <= idx < len(texts):
                scores[idx] = score

        # 检查是否有缺失
        missing = [i for i, s in enumerate(scores) if s is None]
        if missing:
            raise RerankerError(
                f"Reranker 返回结果缺失 {len(missing)}/{len(texts)} 个分数 "
                f"(缺失 index: {missing})"
            )

        return scores  # type: ignore[return-value]

    def rerank_search_hits(
        self,
        query: str,
        hits: List[Dict[str, Any]],
        top_k: int,
        score_threshold: float = 0.0,
    ) -> List[Dict[str, Any]]:
        """对 Milvus 检索结果进行重排序并截断。

        Args:
            query: 用户原始查询。
            hits: Milvus search 返回的结果列表。
            top_k: 最终保留的最大结果数。
            score_threshold: reranker 分数阈值（低于此值的被过滤）。

        Returns:
            按 reranker 分数降序排列的结果列表。
        """
        if not hits:
            return []

        texts = [h.get("text", "") for h in hits]
        try:
            scores = self.rerank(query, texts)
        except RerankerError as e:
            logger.warning("Reranker rerank failed, fallback to original order: %s", e)
            return hits[:top_k]

        # 将 reranker 分数写入每个 hit
        for hit, score in zip(hits, scores):
            hit["score"] = round(score, 6)

        # 按 reranker 分数降序排列
        hits.sort(key=lambda h: h.get("score", 0.0), reverse=True)

        # 阈值过滤
        if score_threshold > 0.0:
            hits = [h for h in hits if h.get("score", 0.0) >= score_threshold]

        return hits[:top_k]


@lru_cache(maxsize=1)
def get_reranker() -> Optional[RerankerClient]:
    """全局单例。未配置时返回 None。"""
    s = get_settings()
    if not s.use_reranker:
        logger.info("Reranker 未配置（RERANKER_BASE_URL 为空），跳过重排序")
        return None
    return RerankerClient(
        base_url=s.RERANKER_BASE_URL,
        model=s.RERANKER_MODEL,
        timeout=s.RERANKER_TIMEOUT,
    )


__all__ = ["RerankerClient", "RerankerError", "get_reranker"]
