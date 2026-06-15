"""文本分块（按 spec §3.2.1：chunk=500, overlap=50）。

实现 RecursiveCharacterTextSplitter 的核心逻辑（不依赖 langchain）：
1. 按段落（\\n\\n）切分
2. 段落过长则按句（。！？!?；;\\n）切分
3. 句仍过长则按固定窗口切
4. 拼接短块，控制 chunk_size 与 overlap

v1.3 新增 TwoStageSplitter：先粗切为 parent chunk，再细切为 child chunk，
实现 Parent-Child 检索模式（嵌入粒度细、上下文窗口大），提高检索精度。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

logger = logging.getLogger(__name__)


_SEPS: tuple[str, ...] = ("\n\n", "\n", "。", "！", "？", "；", ".", "!", "?", ";", " ", "")


@dataclass
class TextSplitter:
    """单级递归分块器。

    将文本按语义边界递归切分为 chunk_size 左右的片段，
    相邻片段间注入 chunk_overlap 的尾首重叠。
    """

    chunk_size: int = 500
    chunk_overlap: int = 50

    def split(self, text: str) -> List[str]:
        if not text or not text.strip():
            return []
        text = text.strip()
        if len(text) <= self.chunk_size:
            return [text]
        rough = self._recursive_split(text, _SEPS)
        merged = self._merge(rough)
        return self._inject_overlap(merged)

    # ---------- 内部 ----------

    def _recursive_split(self, text: str, seps: Tuple[str, ...]) -> List[str]:
        if not seps:
            return list(text)
        sep = seps[0]
        if sep == "":
            return list(text)
        if sep in text:
            parts = text.split(sep)
            out: List[str] = []
            for p in parts:
                out.extend(self._recursive_split(p, seps[1:]) if len(p) > self.chunk_size else [p])
            return [x for x in out if x]
        return self._recursive_split(text, seps[1:])

    def _merge(self, pieces: List[str]) -> List[str]:
        merged: List[str] = []
        buf = ""
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            if len(buf) + len(piece) + 1 <= self.chunk_size:
                buf = (buf + "\n" + piece).strip() if buf else piece
            else:
                if buf:
                    merged.append(buf)
                    buf = piece
                else:
                    merged.extend(self._window_split(piece))
                    buf = ""
        if buf:
            merged.append(buf)
        return merged

    def _window_split(self, text: str) -> List[str]:
        step = max(1, self.chunk_size - self.chunk_overlap)
        return [text[i : i + self.chunk_size] for i in range(0, len(text), step)]

    def _inject_overlap(self, chunks: List[str]) -> List[str]:
        if self.chunk_overlap <= 0 or len(chunks) < 2:
            return chunks
        out: List[str] = []
        prev_tail = ""
        for ch in chunks:
            if prev_tail and ch and not ch.startswith(prev_tail):
                merged = prev_tail + ch
                if len(merged) > self.chunk_size:
                    keep = max(0, self.chunk_size - len(ch))
                    prev_tail_trim = prev_tail[-keep:] if keep else ""
                    ch = (prev_tail_trim + ch)[: self.chunk_size]
                else:
                    ch = merged
            out.append(ch)
            tail_len = min(self.chunk_overlap, len(ch))
            prev_tail = ch[-tail_len:]
        return out


@dataclass
class TwoStageSplitter:
    """两级切片（Parent-Child 分块策略）。

    流程：
    1. 第一级（Parent）：用 parent_size/parent_overlap 切出较大块
    2. 第二级（Child）：在每个 Parent 块内，用 child_size/child_overlap 切出小子块
    3. Child 块用于 Embedding + 检索（粒度细，精度高）
    4. Parent 文本作为 LLM 上下文（窗口大，信息全）

    当 child_size <= 0 时退化为单级 TextSplitter 行为。
    """

    parent_size: int = 600
    parent_overlap: int = 50
    child_size: int = 0       # ≤0 表示不启用两级切片
    child_overlap: int = 20

    def split(self, text: str) -> List[Dict[str, object]]:
        """两级切片。

        Returns:
            [{"parent": "父块文本", "children": ["子块1", "子块2", ...]}, ...]
        """
        if not text or not text.strip():
            return []

        # 第一级：切 Parent
        parent_splitter = TextSplitter(
            chunk_size=self.parent_size,
            chunk_overlap=self.parent_overlap,
        )
        parents = parent_splitter.split(text)
        if not parents:
            return []

        # 第二级：在每个 Parent 内切 Child
        child_splitter = TextSplitter(
            chunk_size=max(self.child_size, 1) if self.child_size > 0 else self.parent_size,
            chunk_overlap=self.child_overlap if self.child_size > 0 else self.parent_overlap,
        )

        result: List[Dict[str, object]] = []
        for parent in parents:
            children = child_splitter.split(parent) if self.child_size > 0 else [parent]
            result.append({
                "parent": parent,
                "children": children,
            })

        logger.info(
            "TwoStageSplitter: %d parents (size=%d, overlap=%d), "
            "child_size=%d, child_overlap=%d",
            len(result), self.parent_size, self.parent_overlap,
            self.child_size, self.child_overlap,
        )
        return result

    def flatten(self, text: str) -> Tuple[List[str], List[str]]:
        """扁平化输出，返回 (all_children, all_parents) 两个等长列表。

        每个 child 对应的 parent 在 all_parents 同位置，
        长度一致，便于后续并行处理（embedding → Milvus）。
        """
        stages = self.split(text)
        all_children: List[str] = []
        all_parents: List[str] = []
        for stage in stages:
            parent = stage["parent"] if isinstance(stage, dict) else ""
            for child in stage.get("children", []) if isinstance(stage, dict) else []:
                all_children.append(child)
                all_parents.append(parent)
        # 确保长度一致
        assert len(all_children) == len(all_parents), (
            f"flatten 结果长度不匹配: children={len(all_children)} vs parents={len(all_parents)}"
        )
        return all_children, all_parents


__all__ = ["TextSplitter", "TwoStageSplitter"]
