"""
写闪写口：校验推进与写闪成败同事务，半截失败整笔回滚。

所有写操作都在 db.immediate_tx() 单写者事务内完成：
- 入槽资格当场经 eligibility.is_eligible() 裁决（只读固件仓物化戳）；
- 槽位快照先存 prev_*，回滚时整笔复原，不留半截脏入槽资格；
- 固件仓校验戳不属写闪事务，回滚不回退戳；
- 事件仅 INSERT 作附件，无权影响任何裁决；
- 「开写绿」是只读派生：提交前经 write_claim 按四路证据复算，证据不齐整笔回滚（臂 1 证据锤）。
"""
from __future__ import annotations

import sqlite3

from app.db import CommitAndRaise, immediate_tx
from app.services.common import now_iso
from app.services.eligibility import is_eligible
from app.services import write_claim


class EligibilityError(CommitAndRaise):
    """入槽资格不过（业务裁决，非系统故障）。拒单留痕随事务提交后再抛出。"""

    def __init__(self, reason: str, order_id: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.order_id = order_id


class ClaimWithdrawn(Exception):
    """开写绿无法由证据重放：整笔回滚，绝不返回绿（臂 1 证据锤）。"""

    def __init__(self, gap: str):
        super().__init__(gap)
        self.gap = gap


class FlashConflict(Exception):
    """槽位有在途写闪等冲突。"""


def _append_event(conn: sqlite3.Connection, kind: str, ref: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        (kind, ref, detail, now_iso()),
    )


def _claim_fields(claim: dict) -> dict:
    """把复算结论平铺进回执；宣称是只读派生，不落表、不另存账。"""
    return {
        "开写宣称": claim["开写宣称"],
        "宣称缺口": claim["宣称缺口"],
        "开写证据": claim["开写证据"],
        "开写宣称口径": write_claim.CLAIM_ARM,
    }


def _load_slot(conn: sqlite3.Connection, board_id: int, target_slot: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM slots WHERE board_id=? AND slot_key=?",
        (board_id, target_slot),
    ).fetchone()


def open_order(board_id: int, target_slot: str, firmware_id: int) -> dict:
    """
    开一笔写闪（单事务）。
    资格不过：同事务落一张「已拒单」留痕，槽位一字不动，提交后抛 EligibilityError。
    资格通过：快照槽位 → 挂「写闪中」单 → 槽位置写闪中，全部同生共死。
    """
    with immediate_tx() as conn:
        board = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
        slot = _load_slot(conn, board_id, target_slot)
        fw = conn.execute("SELECT * FROM firmwares WHERE id=?", (firmware_id,)).fetchone()
        if board is None or slot is None or fw is None:
            # 实体缺失不属于资格问题，直接回滚抛出
            raise FlashConflict("板卡/固件/槽位不存在")

        ts = now_iso()

        # 1) 当场裁决入槽资格（唯一真源：物化戳）
        ok, reason, sealed = is_eligible(conn, firmware_id)
        if not ok:
            cur = conn.execute(
                """
                INSERT INTO flash_orders(board_id, target_slot, firmware_id, status, note,
                                         created_at, sealed_at, slot_id, reject_reason)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (board_id, target_slot, firmware_id, "已拒单", "入槽资格不过，未触槽",
                 ts, fw["verify_state"], slot["id"], reason),
            )
            oid = cur.lastrowid
            _append_event(conn, "写闪拒单", f"order-{oid}",
                          f"{board['name']}/{target_slot} 拒：{reason}")
            raise EligibilityError(reason, oid)

        # 2) 槽位不得有在途写闪（同事务内复查，挡双人并发开单）
        busy = conn.execute(
            "SELECT id FROM flash_orders WHERE board_id=? AND target_slot=? AND status='写闪中'",
            (board_id, target_slot),
        ).fetchone()
        if busy or slot["write_state"] == "写闪中":
            raise FlashConflict(f"槽 {target_slot} 已有在途写闪，禁止并发挂单")

        # 3) 快照槽位旧账（回滚的唯一依据）
        conn.execute(
            "UPDATE slots SET prev_firmware_id=?, prev_write_state=?, prev_role=? WHERE id=?",
            (slot["firmware_id"], slot["write_state"], slot["role"], slot["id"]),
        )

        # 4) 挂单 + 占槽同事务
        cur = conn.execute(
            """
            INSERT INTO flash_orders(board_id, target_slot, firmware_id, status, note,
                                     created_at, sealed_at, slot_id, reject_reason)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (board_id, target_slot, firmware_id, "写闪中", f"跟戳开写：{sealed['verify_state']}",
             ts, sealed["verify_state"], slot["id"], None),
        )
        oid = cur.lastrowid
        conn.execute(
            "UPDATE slots SET write_state='写闪中', firmware_id=? WHERE id=?",
            (firmware_id, slot["id"]),
        )
        _append_event(conn, "写闪", f"order-{oid}",
                      f"开写 {board['name']}/{target_slot} ← {fw['name']}@{fw['version']}（戳={sealed['verify_state']}）")

        # 5) 提交前当场复算开写宣称：证据不齐则整笔回滚，绝不返回绿
        claim = write_claim.evaluate_success(conn, oid)
        if claim["开写宣称"] != "已核":
            raise ClaimWithdrawn(claim["宣称缺口"] or "开写证据不可核")

        return {**dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()),
                **_claim_fields(claim)}


def close_order(oid: int) -> dict:
    """写闪成功收口：单 → 已完成，槽 → 完好。戳不动。"""
    with immediate_tx() as conn:
        o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
        if o is None:
            raise FlashConflict("写闪单不存在")
        if o["status"] != "写闪中":
            return dict(o)
        conn.execute("UPDATE flash_orders SET status='已完成', note=? WHERE id=?",
                     ("写闪收口成功，槽位完好", oid))
        conn.execute(
            "UPDATE slots SET write_state='完好' WHERE id=?",
            (o["slot_id"],),
        )
        _append_event(conn, "写闪收口", f"order-{oid}", "已完成，槽位转完好")
        claim = write_claim.evaluate_success(conn, oid)
        if claim["开写宣称"] != "已核":
            raise ClaimWithdrawn(claim["宣称缺口"] or "收口后开写证据不可核")
        return {**dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()),
                **_claim_fields(claim)}


def rollback_order(oid: int) -> dict:
    """
    半截失败整笔回滚：单 → 已回滚，槽位按 prev_* 快照复原。
    固件仓物化戳不在本事务内，保持原状（测试显式核戳不回退）。
    """
    with immediate_tx() as conn:
        o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
        if o is None:
            raise FlashConflict("写闪单不存在")
        if o["status"] != "写闪中":
            return dict(o)
        slot = conn.execute("SELECT * FROM slots WHERE id=?", (o["slot_id"],)).fetchone()
        conn.execute(
            "UPDATE slots SET firmware_id=?, write_state=?, role=? WHERE id=?",
            (slot["prev_firmware_id"], slot["prev_write_state"], slot["prev_role"], slot["id"]),
        )
        conn.execute(
            "UPDATE flash_orders SET status='已回滚', note=? WHERE id=?",
            ("半截失败，整笔回滚，槽位复原", oid),
        )
        _append_event(
            conn, "写闪回滚", f"order-{oid}",
            f"槽位复原为 fw={slot['prev_firmware_id']} / {slot['prev_write_state']}；戳不回退",
        )
        return dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone())


def retarget_order(oid: int, new_firmware_id: int) -> dict:
    """
    写闪中途改目标包（单事务）：
    - 新包资格不过 → 整笔不动，旧目标包与槽位保持原样，抛 EligibilityError（拒单留痕为附件事件）；
    - 资格通过 → 单与槽的 firmware_id 同事务切换。
    """
    with immediate_tx() as conn:
        o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
        if o is None:
            raise FlashConflict("写闪单不存在")
        if o["status"] != "写闪中":
            raise FlashConflict("仅写闪中的单可改目标包")
        ok, reason, sealed = is_eligible(conn, new_firmware_id)
        if not ok:
            _append_event(conn, "改包拒单", f"order-{oid}", f"改目标包被拒：{reason}")
            raise EligibilityError(reason, oid)
        conn.execute("UPDATE flash_orders SET firmware_id=?, sealed_at=? WHERE id=?",
                     (new_firmware_id, sealed["verify_state"], oid))
        conn.execute("UPDATE slots SET firmware_id=? WHERE id=?",
                     (new_firmware_id, o["slot_id"]))
        _append_event(conn, "改目标包", f"order-{oid}",
                      f"在途单改挂 fw-{new_firmware_id}（戳={sealed['verify_state']}）")
        claim = write_claim.evaluate_success(conn, oid)
        if claim["开写宣称"] != "已核":
            raise ClaimWithdrawn(claim["宣称缺口"] or "改包后开写证据不可核")
        return {**dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()),
                **_claim_fields(claim)}
