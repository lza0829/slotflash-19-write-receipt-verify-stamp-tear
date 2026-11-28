"""
两条入槽资格路由的对照参考（核验用，业务代码不 import 本模块的臂 B）。

同一份世界状态下，两条臂给出各自结论。本仓服务只允许与臂 A 一致；
臂 B 仅用于把「对戳已亮写闪仍拒」等分歧情形拆开核，证明两种口径没有被混成一锅。
"""
from __future__ import annotations

import sqlite3

# 臂 A：固件仓物化校验戳。只读 firmwares，不碰 events。
def arm_a_stamp(conn: sqlite3.Connection, firmware_id: int) -> bool:
    row = conn.execute(
        "SELECT verify_state, verify_progress, digest_matched FROM firmwares WHERE id=?",
        (firmware_id,),
    ).fetchone()
    if row is None:
        return False
    return (
        row["verify_state"] == "已校验"
        and row["verify_progress"] == 100
        and row["digest_matched"] == 1
    )


# 臂 B：写闪单落成事件链重放，戳只当缓存。
# 重放规则：取该目标包最新一张已落成（非写闪中、非已拒单）的写闪单，
# 链尾为「已完成」即有资格；链尾「已回滚」或无链则无资格。
def arm_b_event_chain(conn: sqlite3.Connection, firmware_id: int) -> bool:
    row = conn.execute(
        """
        SELECT status FROM flash_orders
        WHERE firmware_id=? AND status IN ('已完成','已回滚')
        ORDER BY id DESC LIMIT 1
        """,
        (firmware_id,),
    ).fetchone()
    return bool(row and row["status"] == "已完成")


# 分歧场景矩阵：测试对每个场景断言两臂分别给出这里的期望
DIVERGENCE_CASES = [
    # 场景, 构造说明, 臂A期望, 臂B期望
    ("戳亮且无任何写闪历史", "已校验包从未开过单", True, False),
    ("戳亮但历史写闪已回滚", "最新落成单为已回滚", True, False),
    ("戳未亮却有已完成写闪单", "流水里存在成功链（缓存戳未刷）", False, True),
    ("戳亮且有已完成写闪单", "两臂都认", True, True),
    ("戳未亮且无链", "两臂都拒", False, False),
]
