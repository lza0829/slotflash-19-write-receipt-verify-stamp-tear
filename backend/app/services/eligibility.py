"""
入槽资格唯一真源（臂 A：固件仓物化校验戳）。

全仓只允许通过本模块判定「包能否入槽」。
- 只认 firmwares.verify_state 这枚物化戳；
- 事件流水（events）在本模块中完全不出现，结构上禁止用流水偷改/反推资格；
- 四路读侧与写闪口都调同一个函数，杜绝双账。
"""
from __future__ import annotations

import sqlite3

from app.db import SEALED

# 拒绝原因口径（测试与前端都按这套文案核）
REJECT_NO_FIRMWARE = "固件包不存在"
REJECT_NOT_SEALED = "物化校验戳未亮（非已校验），禁止入槽"
REJECT_DIGEST_MISMATCH = "摘要不符，戳不合法"
REJECT_PROGRESS_INCOMPLETE = "摘要进度未达 100%，戳未盖全"


def firmware_sealed(conn: sqlite3.Connection, firmware_id: int) -> sqlite3.Row | None:
    """返回戳已合法盖下的固件行；否则 None。"""
    row = conn.execute(
        "SELECT * FROM firmwares WHERE id=?", (firmware_id,)
    ).fetchone()
    if row is None:
        return None
    if row["verify_state"] != SEALED:
        return None
    # 双保险：即便有人绕过触发器，也不承认残缺戳
    if row["digest_matched"] != 1 or row["verify_progress"] != 100:
        return None
    return row


def is_eligible(conn: sqlite3.Connection, firmware_id: int) -> tuple[bool, str | None, sqlite3.Row | None]:
    """
    入槽资格判定（全局唯一入口）。
    返回 (是否合格, 拒绝原因, 固件行)。只读物化戳，不读事件流水。
    """
    row = conn.execute("SELECT * FROM firmwares WHERE id=?", (firmware_id,)).fetchone()
    if row is None:
        return False, REJECT_NO_FIRMWARE, None
    if row["verify_state"] != SEALED:
        return False, REJECT_NOT_SEALED, None
    if row["digest_matched"] != 1:
        return False, REJECT_DIGEST_MISMATCH, None
    if row["verify_progress"] != 100:
        return False, REJECT_PROGRESS_INCOMPLETE, None
    return True, None, row
