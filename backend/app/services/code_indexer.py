"""代码知识库索引服务。

将 Git 仓库中的代码按语义单元分块，嵌入到 Milvus 向量库中，
支持后续的代码语义检索，为 diff 影响分析提供上下文。

分块策略：
- Python: 按函数/类分块，附带模块级上下文
- Vue/JS/TS: 按文件分块（组件/视图/Store/API 各一个 chunk）
- 其他: 按文件分块，每 2000 字符一个 chunk

每个 chunk 的 metadata 包含：
- repo_id, repo_name: 来源仓库
- file_path: 文件路径
- symbol: 函数/类/组件名（可空）
- chunk_type: file/function/class/component/store/api/router
- language: python/vue/javascript/typescript
- start_line, end_line: 行号范围
- imports: 该文件的 import 列表
- feature: 功能点标注（可 LLM 推断 or 手动标注）
"""
from __future__ import annotations

import ast as py_ast
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import get_settings
from app.services.embedding_client import get_embedding_client
from app.services.git_service import DiffFile, GitService, RepoConfig, get_git_service
from app.services.milvus_client import get_milvus_store

logger = logging.getLogger(__name__)

# 支持索引的扩展名
_INDEXABLE_EXTENSIONS = {
    ".py", ".vue", ".js", ".ts", ".jsx", ".tsx",
    ".md", ".txt", ".json", ".yaml", ".yml",
}

# 跳过的目录
_SKIP_DIRS = {
    "node_modules", ".git", "__pycache__", ".venv", "venv",
    "dist", "build", ".next", ".nuxt", "coverage",
    ".idea", ".vscode", ".sisyphus",
}


@dataclass
class CodeChunk:
    """一个代码分块。"""
    text: str                           # 代码文本
    repo_id: str                        # 仓库 ID
    repo_name: str                      # 仓库名
    file_path: str                      # 文件路径
    symbol: str = ""                    # 函数/类/组件名
    chunk_type: str = "file"            # file/function/class/component/store/api/router
    language: str = ""                  # python/vue/javascript/typescript
    start_line: int = 0
    end_line: int = 0
    imports: List[str] = field(default_factory=list)
    feature: str = ""                   # 功能点标注
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------- 语言检测 ----------


def _detect_language(file_path: str) -> str:
    ext = Path(file_path).suffix.lower()
    return {
        ".py": "python",
        ".vue": "vue",
        ".js": "javascript",
        ".ts": "typescript",
        ".jsx": "javascript",
        ".tsx": "typescript",
        ".md": "markdown",
        ".txt": "text",
        ".json": "json",
    }.get(ext, "unknown")


def _detect_chunk_type(file_path: str) -> str:
    """根据文件路径推断 chunk 类型。"""
    p = file_path.replace("\\", "/")
    if "/stores/" in p or p.endswith("store.js") or p.endswith("Store.js"):
        return "store"
    if "/api/" in p or "/services/" in p:
        return "api"
    if "/router/" in p or "router.js" in p or "router.ts" in p:
        return "router"
    if "/views/" in p or "/pages/" in p:
        return "view"
    if "/components/" in p:
        return "component"
    if p.endswith(".vue"):
        return "vue-file"
    return "file"


# ---------- Python 分块器 ----------


def _extract_imports_python(source: str) -> List[str]:
    """从 Python 源码提取 import 列表。"""
    try:
        tree = py_ast.parse(source)
    except SyntaxError:
        return []
    imports = []
    for node in py_ast.walk(tree):
        if isinstance(node, py_ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, py_ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                imports.append(f"{module}.{alias.name}")
    return imports


def _chunk_python(file_path: str, source: str, repo_id: str, repo_name: str) -> List[CodeChunk]:
    """将 Python 源码按函数/类分块。"""
    language = "python"
    chunk_type = _detect_chunk_type(file_path)
    imports = _extract_imports_python(source)

    try:
        tree = py_ast.parse(source)
    except SyntaxError:
        # 解析失败，按文件整体分块
        return [CodeChunk(
            text=source[:8000],
            repo_id=repo_id, repo_name=repo_name,
            file_path=file_path, chunk_type=chunk_type,
            language=language, imports=imports,
        )]

    chunks: List[CodeChunk] = []
    lines = source.splitlines()

    for node in py_ast.iter_child_nodes(tree):
        if isinstance(node, (py_ast.FunctionDef, py_ast.AsyncFunctionDef)):
            name = node.name
            start = node.lineno - 1
            end = node.end_lineno or start + 1
            body = "\n".join(lines[start:end])
            if len(body) > 8000:
                body = body[:8000]
            chunks.append(CodeChunk(
                text=body,
                repo_id=repo_id, repo_name=repo_name,
                file_path=file_path, symbol=name,
                chunk_type="function", language=language,
                start_line=start + 1, end_line=end,
                imports=imports,
            ))
        elif isinstance(node, py_ast.ClassDef):
            name = node.name
            start = node.lineno - 1
            end = node.end_lineno or start + 1
            body = "\n".join(lines[start:end])
            if len(body) > 8000:
                body = body[:8000]
            chunks.append(CodeChunk(
                text=body,
                repo_id=repo_id, repo_name=repo_name,
                file_path=file_path, symbol=name,
                chunk_type="class", language=language,
                start_line=start + 1, end_line=end,
                imports=imports,
            ))

    # 如果没有提取到任何函数/类（比如纯 import 文件或脚本），按文件整体分块
    if not chunks:
        # 按 2000 字符窗口切分
        for i in range(0, len(source), 2000):
            chunk_text = source[i:i + 2000]
            chunks.append(CodeChunk(
                text=chunk_text,
                repo_id=repo_id, repo_name=repo_name,
                file_path=file_path, chunk_type=chunk_type,
                language=language, imports=imports,
            ))

    return chunks


# ---------- Vue/JS/TS 分块器 ----------


def _extract_imports_js(source: str) -> List[str]:
    """从 JS/TS/Vue 源码提取 import 列表。"""
    imports = []
    for m in re.finditer(r"""import\s+.*?\s+from\s+['"]([^'"]+)['"]""", source):
        imports.append(m.group(1))
    for m in re.finditer(r"""import\s+['"]([^'"]+)['"]""", source):
        imports.append(m.group(1))
    return imports


def _extract_vue_sections(source: str) -> Dict[str, str]:
    """从 Vue 文件中提取各部分。"""
    sections: Dict[str, str] = {}

    # <script setup>
    m = re.search(r"<script\b[^>]*>([\s\S]*?)</script>", source)
    if m:
        sections["script"] = m.group(1)

    # <template>
    m = re.search(r"<template\b[^>]*>([\s\S]*?)</template>", source)
    if m:
        sections["template"] = m.group(1)

    # <style>
    m = re.search(r"<style\b[^>]*>([\s\S]*?)</style>", source)
    if m:
        sections["style"] = m.group(1)

    return sections


def _chunk_vue(file_path: str, source: str, repo_id: str, repo_name: str) -> List[CodeChunk]:
    """将 Vue 文件分块：script + template 各一个 chunk。"""
    language = "vue"
    chunk_type = _detect_chunk_type(file_path)
    imports = _extract_imports_js(source)
    sections = _extract_vue_sections(source)
    chunks: List[CodeChunk] = []

    # script 部分
    if "script" in sections:
        script = sections["script"]
        if len(script) > 8000:
            script = script[:8000]
        chunks.append(CodeChunk(
            text=script,
            repo_id=repo_id, repo_name=repo_name,
            file_path=file_path, symbol="script",
            chunk_type=chunk_type, language=language,
            imports=imports,
        ))

    # template 部分
    if "template" in sections:
        tpl = sections["template"]
        if len(tpl) > 4000:
            tpl = tpl[:4000]
        chunks.append(CodeChunk(
            text=tpl,
            repo_id=repo_id, repo_name=repo_name,
            file_path=file_path, symbol="template",
            chunk_type="template", language=language,
        ))

    # 如果没提取到 section，整体分块
    if not chunks:
        for i in range(0, len(source), 2000):
            chunks.append(CodeChunk(
                text=source[i:i + 2000],
                repo_id=repo_id, repo_name=repo_name,
                file_path=file_path, chunk_type=chunk_type,
                language=language, imports=imports,
            ))

    return chunks


def _chunk_js_ts(file_path: str, source: str, repo_id: str, repo_name: str) -> List[CodeChunk]:
    """将 JS/TS 文件按函数/对象分块，大文件按窗口切分。"""
    ext = Path(file_path).suffix.lower()
    language = "typescript" if ext in (".ts", ".tsx") else "javascript"
    chunk_type = _detect_chunk_type(file_path)
    imports = _extract_imports_js(source)

    # 尝试按顶层函数/const/export 分块
    chunks: List[CodeChunk] = []
    lines = source.splitlines()

    # 匹配 export function/const/class 或 function/class
    pattern = re.compile(
        r"^(export\s+)?(async\s+)?(function|const|class|export\s+default)\s+(\w+)"
    )
    positions: List[tuple] = []
    for i, line in enumerate(lines):
        if pattern.match(line.strip()):
            positions.append((i, pattern.match(line.strip()).group(4)))

    if positions and len(source) < 10000:
        # 按函数边界分块
        for idx, (start, name) in enumerate(positions):
            end = positions[idx + 1][0] if idx + 1 < len(positions) else len(lines)
            body = "\n".join(lines[start:end])
            if len(body) > 8000:
                body = body[:8000]
            chunks.append(CodeChunk(
                text=body,
                repo_id=repo_id, repo_name=repo_name,
                file_path=file_path, symbol=name,
                chunk_type="function", language=language,
                start_line=start + 1, end_line=end,
                imports=imports,
            ))

    if not chunks:
        # 按窗口切分
        for i in range(0, len(source), 2000):
            chunk_text = source[i:i + 2000]
            chunks.append(CodeChunk(
                text=chunk_text,
                repo_id=repo_id, repo_name=repo_name,
                file_path=file_path, chunk_type=chunk_type,
                language=language, imports=imports,
            ))

    return chunks


# ---------- 主索引服务 ----------


# 功能点推断规则（基于路径关键词）
_FEATURE_RULES: Dict[str, List[str]] = {
    "多轮对话": ["chat", "message", "dialog", "conversation", "session"],
    "会话管理": ["session", "sidebar", "layout"],
    "知识库管理": ["knowledge", "upload", "document", "kb"],
    "文档上传": ["upload", "file"],
    "历史记录": ["history"],
    "导出功能": ["export", "download"],
    "快捷生成": ["generate"],
    "用户认证": ["auth", "login", "register", "password"],
    "API 路由": ["router", "route", "api"],
    "数据模型": ["model", "schema", "database"],
    "配置管理": ["config", "setting", "env"],
}


def _infer_feature(file_path: str) -> str:
    """根据文件路径推断功能点。"""
    p = file_path.lower().replace("\\", "/")
    for feature, keywords in _FEATURE_RULES.items():
        for kw in keywords:
            if kw in p:
                return feature
    return ""


class CodeIndexer:
    """代码索引器：将仓库代码分块并写入 Milvus。"""

    def __init__(self) -> None:
        self._embedder = get_embedding_client()
        self._store = None  # lazy init
        self._git = get_git_service()

    @property
    def store(self):
        """获取 Milvus store（首次使用时自动连接）。"""
        if self._store is None:
            self._store = get_milvus_store()
        return self._store

    def _ensure_code_collection(self) -> None:
        """确保代码索引 collection 存在。"""
        collection = "code_chunks"
        from pymilvus import DataType
        client = self.store.client

        if client.has_collection(collection):
            return

        schema = client.create_schema(auto_id=True, enable_dynamic_field=False)
        schema.add_field("id", DataType.INT64, is_primary=True)
        schema.add_field("repo_id", DataType.VARCHAR, max_length=64)
        schema.add_field("file_path", DataType.VARCHAR, max_length=512)
        schema.add_field("symbol", DataType.VARCHAR, max_length=256)
        schema.add_field("chunk_type", DataType.VARCHAR, max_length=32)
        schema.add_field("language", DataType.VARCHAR, max_length=16)
        schema.add_field("start_line", DataType.INT64)
        schema.add_field("end_line", DataType.INT64)
        schema.add_field("text", DataType.VARCHAR, max_length=8192)
        schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=self._embedder.dim)
        schema.add_field("metadata", DataType.JSON)

        index_params = client.prepare_index_params()
        index_params.add_index(
            field_name="embedding",
            index_type="HNSW",
            metric_type="COSINE",
            params={"M": 16, "efConstruction": 200},
        )
        client.create_collection(
            collection_name=collection,
            schema=schema,
            index_params=index_params,
        )
        logger.info("Created code_chunks collection (dim=%d)", self._embedder.dim)

    def index_repo(self, config: RepoConfig, progress_callback=None) -> Dict[str, int]:
        """索引整个仓库。返回统计信息。"""
        self._ensure_code_collection()
        local_path = Path(config.local_path) if config.local_path else self._git.base_dir / config.id
        if not local_path.exists():
            logger.warning("Repo path not found: %s", local_path)
            return {"files": 0, "chunks": 0, "embedded": 0}

        # 收集所有可索引文件
        all_chunks: List[CodeChunk] = []
        indexed_files = 0

        for root, dirs, files in os.walk(str(local_path)):
            # 跳过无关目录
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            for fname in files:
                fpath = Path(root) / fname
                ext = fpath.suffix.lower()
                if ext not in _INDEXABLE_EXTENSIONS:
                    continue
                rel = str(fpath.relative_to(local_path))
                try:
                    source = fpath.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                if not source.strip():
                    continue

                chunks = self._chunk_file(rel, source, config.id, config.name)
                # 推断功能点
                feature = _infer_feature(rel)
                for c in chunks:
                    c.feature = feature
                all_chunks.extend(chunks)
                indexed_files += 1

                if progress_callback:
                    progress_callback(indexed_files, len(all_chunks))

        if not all_chunks:
            return {"files": 0, "chunks": 0, "embedded": 0}

        # 批量嵌入
        batch_size = 32
        total_embedded = 0
        collection = "code_chunks"

        for i in range(0, len(all_chunks), batch_size):
            batch = all_chunks[i:i + batch_size]
            texts = [c.text for c in batch]
            try:
                embeddings = self._embedder.embed(texts)
            except Exception as e:
                logger.error("Embedding batch %d failed: %s", i // batch_size, e)
                continue

            rows = []
            for chunk, emb in zip(batch, embeddings):
                meta = {
                    "repo_name": chunk.repo_name,
                    "symbol": chunk.symbol,
                    "chunk_type": chunk.chunk_type,
                    "language": chunk.language,
                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line,
                    "imports": chunk.imports,
                    "feature": chunk.feature,
                }
                rows.append({
                    "repo_id": chunk.repo_id,
                    "file_path": chunk.file_path,
                    "symbol": chunk.symbol,
                    "chunk_type": chunk.chunk_type,
                    "language": chunk.language,
                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line,
                    "text": chunk.text[:8192],
                    "embedding": emb,
                    "metadata": meta,
                })

            try:
                self.store.client.insert(
                    collection_name=collection,
                    data=rows,
                )
                total_embedded += len(rows)
            except Exception as e:
                logger.error("Insert batch %d failed: %s", i // batch_size, e)

        # flush
        try:
            self.store.client.flush(collection)
        except Exception:
            pass

        stats = {"files": indexed_files, "chunks": len(all_chunks), "embedded": total_embedded}
        logger.info(
            "Indexed repo %s: %s", config.name, stats
        )
        return stats

    def _chunk_file(self, file_path: str, source: str, repo_id: str, repo_name: str) -> List[CodeChunk]:
        """根据文件类型选择分块器。"""
        ext = Path(file_path).suffix.lower()
        if ext == ".py":
            return _chunk_python(file_path, source, repo_id, repo_name)
        elif ext == ".vue":
            return _chunk_vue(file_path, source, repo_id, repo_name)
        elif ext in (".js", ".ts", ".jsx", ".tsx"):
            return _chunk_js_ts(file_path, source, repo_id, repo_name)
        else:
            # 通用：按窗口切分
            language = _detect_language(file_path)
            chunk_type = _detect_chunk_type(file_path)
            chunks = []
            for i in range(0, len(source), 2000):
                chunks.append(CodeChunk(
                    text=source[i:i + 2000],
                    repo_id=repo_id, repo_name=repo_name,
                    file_path=file_path, chunk_type=chunk_type,
                    language=language,
                ))
            return chunks

    def search_code(self, query: str, top_k: int = 10, repo_id: str = "") -> List[Dict[str, Any]]:
        """语义搜索代码。"""
        collection = "code_chunks"
        try:
            qv = self._embedder.embed_query(query)
        except Exception as e:
            logger.error("Embedding query failed: %s", e)
            return []

        flt = f'repo_id == "{repo_id}"' if repo_id else ""
        self._ensure_code_collection()
        try:
            results = self.store.client.search(
                collection_name=collection,
                data=[qv],
                anns_field="embedding",
                search_params={"metric_type": "COSINE", "params": {"ef": 64}},
                limit=top_k,
                filter=flt or None,
                output_fields=["repo_id", "file_path", "symbol", "chunk_type",
                               "language", "start_line", "end_line", "text", "metadata"],
            )
        except Exception as e:
            logger.error("Code search failed: %s", e)
            return []

        if not results or not results[0]:
            return []

        out = []
        for hit in results[0]:
            score = float(hit.get("distance", 0.0))
            entity = hit.get("entity", {}) or {}
            meta = entity.get("metadata", {})
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except Exception:
                    meta = {}
            out.append({
                "chunk_id": int(hit.get("id", 0)),
                "repo_id": entity.get("repo_id", ""),
                "file_path": entity.get("file_path", ""),
                "symbol": entity.get("symbol", ""),
                "chunk_type": entity.get("chunk_type", ""),
                "language": entity.get("language", ""),
                "start_line": int(entity.get("start_line", 0)),
                "end_line": int(entity.get("end_line", 0)),
                "text": entity.get("text", ""),
                "score": score,
                "metadata": meta,
            })
        return out

    def delete_by_repo(self, repo_id: str) -> int:
        """删除某个仓库的所有索引。"""
        collection = "code_chunks"
        try:
            result = self.store.client.delete(
                collection_name=collection,
                filter=f'repo_id == "{repo_id}"',
            )
            try:
                self.store.client.flush(collection)
            except Exception:
                pass
            if isinstance(result, dict):
                return int(result.get("delete_count", 0))
            return 0
        except Exception as e:
            logger.error("Delete by repo failed: %s", e)
            return 0

    def count(self) -> int:
        collection = "code_chunks"
        try:
            return self.store.client.get_collection_stats(collection).get("row_count", 0)
        except Exception:
            return 0


# ---- 单例 ----

_code_indexer: Optional[CodeIndexer] = None


def get_code_indexer() -> CodeIndexer:
    global _code_indexer
    if _code_indexer is None:
        _code_indexer = CodeIndexer()
    return _code_indexer
