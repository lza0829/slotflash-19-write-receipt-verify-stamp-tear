from __future__ import annotations
import os
from pathlib import Path

# 默认库路径；实际路径在每次连接时从环境变量动态解析（便于测试与多实例）
DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "slotflash.db"
PROJECT_NAME = "槽闪"


def resolve_db_path() -> Path:
    p = Path(os.environ.get("SLOTFLASH_DB", str(DEFAULT_DB_PATH)))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p
