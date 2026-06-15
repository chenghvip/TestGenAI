"""包初始化：暴露全局配置入口。"""
from app.config import get_settings, Settings

__all__ = ["get_settings", "Settings"]
