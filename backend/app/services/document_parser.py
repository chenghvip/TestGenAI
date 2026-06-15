"""文档解析（按 spec §2.2 + §3.2.1）。

支持：
- .pdf   → pypdf
- .docx  → python-docx
- .txt   → utf-8 / gbk 回退
- .md    → 去除 markdown 控制符，保留正文
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Callable, Dict

logger = logging.getLogger(__name__)


class ParseError(RuntimeError):
    """文档解析失败。"""


def _read_text(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "gbk", "gb18030", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ParseError(f"无法解码文本文件: {path}")


def _parse_pdf(path: Path) -> str:
    from pypdf import PdfReader  # type: ignore

    try:
        reader = PdfReader(str(path))
    except Exception as e:  # noqa: BLE001
        raise ParseError(f"PDF 解析失败: {e}") from e
    parts: list[str] = []
    for i, page in enumerate(reader.pages):
        try:
            txt = page.extract_text() or ""
        except Exception as e:  # noqa: BLE001
            logger.warning("PDF page %d extract failed: %s", i, e)
            txt = ""
        if txt:
            parts.append(txt)
    return "\n\n".join(parts)


def _parse_docx(path: Path) -> str:
    import docx  # type: ignore

    try:
        doc = docx.Document(str(path))
    except Exception as e:  # noqa: BLE001
        raise ParseError(f"DOCX 解析失败: {e}") from e
    parts: list[str] = []
    for para in doc.paragraphs:
        if para.text:
            parts.append(para.text)
    # 表格内文本
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text:
                    parts.append(cell.text)
    return "\n".join(parts)


def _parse_md(path: Path) -> str:
    """读取 markdown → 去掉控制符，保留正文 + 结构标记。"""
    raw = _read_text(path)
    # 去除代码块（保留行作为提示）
    # 简单处理：去掉 ``` 包裹，保留内部文本
    raw = re.sub(r"```[\s\S]*?```", lambda m: m.group(0).replace("```", ""), raw)
    # 标题标记转纯文本
    raw = re.sub(r"^#{1,6}\s*", "", raw, flags=re.MULTILINE)
    # 行内代码 `code` → code
    raw = re.sub(r"`([^`]+)`", r"\1", raw)
    # 链接 [text](url) → text
    raw = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", raw)
    # 图片 ![alt](url) → alt
    raw = re.sub(r"!\[([^\]]*)\]\([^\)]+\)", r"\1", raw)
    # 强调 * / **
    raw = re.sub(r"\*\*([^*]+)\*\*", r"\1", raw)
    raw = re.sub(r"\*([^*]+)\*", r"\1", raw)
    return raw.strip()


def _parse_txt(path: Path) -> str:
    return _read_text(path)


_PARSERS: Dict[str, Callable[[Path], str]] = {
    "pdf": _parse_pdf,
    "docx": _parse_docx,
    "md": _parse_md,
    "txt": _parse_txt,
}


def parse_document(file_path: str | Path, file_type: str) -> str:
    """统一入口：file_type ∈ {"pdf","docx","md","txt"}（小写、不含点）。"""
    path = Path(file_path)
    if not path.exists():
        raise ParseError(f"文件不存在: {path}")
    parser = _PARSERS.get(file_type.lower())
    if parser is None:
        raise ParseError(f"不支持的文件类型: {file_type}")
    text = parser(path)
    if not text or not text.strip():
        raise ParseError("解析结果为空（可能文件是扫描件 / 加密）")
    return text


def detect_file_type(filename: str) -> str:
    """从文件名取扩展名。返回小写、不含点的扩展名。"""
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix not in _PARSERS:
        raise ParseError(f"不支持的文件类型: .{suffix}")
    return suffix
