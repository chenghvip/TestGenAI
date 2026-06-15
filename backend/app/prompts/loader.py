"""Prompt 加载器：从 .md 文件中读取 Prompt 模板。

用法:
    from app.prompts.loader import load_prompt
    system_prompt = load_prompt("system")

所有 .md 文件存放在 backend/app/prompts/ 目录下，
便于非开发人员直接编辑维护。
"""
from __future__ import annotations

from pathlib import Path

_PROMPT_DIR = Path(__file__).parent


def load_prompt(name: str) -> str:
    """读取 prompts/{name}.md 文件内容。

    Args:
        name: Prompt 文件名（不含 .md 后缀）。

    Returns:
        文件内容，前后空白已去除。

    Raises:
        FileNotFoundError: 文件不存在。
    """
    path = _PROMPT_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt 文件不存在: {path}")
    return path.read_text(encoding="utf-8").strip()
