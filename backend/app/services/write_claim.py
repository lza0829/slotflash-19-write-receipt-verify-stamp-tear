"""
开写宣称复算（臂 1：证据锤，写死唯一口径）。

「开写已绿」不是可自证的灯，也不是可先绿后钉缺口的账。它是只读派生结论：
必须能由四路证据同屏重放，缺任一侧即撤回。

四路证据：
1. 固件仓校验戳：firmwares.verify_state='已校验' 且进度 100%、摘要相符（复用 eligibility.is_eligible）；
2. 写闪目标包：flash_orders 的目标包 / 槽 / 开写戳快照一致；
3. 校验屏包格：由同一 is_eligible() 派生为「可入槽」（此处由 1 保证，读侧另投影）；
4. 事件旁读：order-<id> 存在「写闪」与「写闪收口」事件，且 at 不早于单据 created_at。

本模块只读，既不落表也不写 settings；不持有第二本账。
"""
from __future__ import annotations

import sqlite3

from app.services.eligibility import is_eligible

CLAIM_ARM = "臂1-证据锤：戳∪目标包∪包格∪事件旁读同屏可核"

# 证据腿口径（前端/测试按这套键核，不许改名）
LEG_STAMP = "校验戳"
LEG_ORDER = "目标包"
LEG_PANEL = "包格"
LEG_EVENT = "事件旁读"

# 仅这两类成功态单据才会被当作「开写绿」宣称；其余状态本就没有绿可撤
GREEN_STATUSES = ("写闪中", "已完成")

# 事件旁读要求：开写事件 + 收口事件
OPEN_EVENT_KIND = "写闪"
CLOSE_EVENT_KIND = "写闪收口"


def _norm(row: sqlite3.Row | dict | None, key: str):
    if row is None:
        return None
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def _event_times(conn: sqlite3.Connection, oid: int) -> tuple[str | None, str | None]:
    rows = conn.execute(
        "SELECT kind, at FROM events WHERE ref=? ORDER BY id", (f"order-{oid}",)
    ).fetchall()
    opened = None
    closed = None
    for r in rows:
        kind = r["kind"]
        if kind == OPEN_EVENT_KIND and opened is None:
            opened = r["at"]
        elif kind == CLOSE_EVENT_KIND and closed is None:
            closed = r["at"]
    return opened, closed


def evaluate(conn: sqlite3.Connection, order: sqlite3.Row | dict) -> dict:
    """
    复算一笔写闪单的开写宣称。

    返回：
      {
        "开写宣称": "已核" | "已撤回" | "无宣称",
        "宣称缺口": None | 缺口文案,
        "开写证据": {腿名: {"可核": bool, "说明": str}},
      }

    - 单据状态不是成功态（已拒单/已回滚/不存在）：无宣称可谈，返回 无宣称；
    - 四腿全可核：已核；
    - 任一腿不可核：已撤回，附缺口文案（臂 1 结论）。
    """
    legs: dict[str, dict] = {}

    if order is None:
        return {
            "开写宣称": "无宣称",
            "宣称缺口": "写闪单不存在",
            "开写证据": {},
        }

    oid = _norm(order, "id")
    fid = _norm(order, "firmware_id")
    status = _norm(order, "status")
    slot_id = _norm(order, "slot_id")
    created_at = _norm(order, "created_at")
    sealed_at = _norm(order, "sealed_at")

    if status not in GREEN_STATUSES:
        return {
            "开写宣称": "无宣称",
            "宣称缺口": None,
            "开写证据": {},
        }

    # 腿 1：固件仓物化校验戳
    ok_stamp, reason_stamp, _ = is_eligible(conn, fid) if fid is not None else (False, "目标包缺失", None)
    legs[LEG_STAMP] = {
        "可核": bool(ok_stamp),
        "说明": "物化戳=已校验" if ok_stamp else (reason_stamp or "戳未亮"),
    }

    # 腿 2：写闪目标包（单据目标包存在、开写戳快照对得上；在途单还须与槽同态）
    #
    # 已完成单的槽可被后一笔单合法复用，故不对「槽当前挂包/写态」提要求——
    # 那会把历史绿误撤。在途单则必须与槽同态，否则就是半截撕裂。
    fw_row = (
        conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone()
        if fid is not None else None
    )
    order_ok = fid is not None and slot_id is not None
    order_note = "目标包与槽位齐全"
    if order_ok:
        slot = conn.execute("SELECT * FROM slots WHERE id=?", (slot_id,)).fetchone()
        if slot is None:
            order_ok = False
            order_note = "单挂槽位不存在"
        elif fw_row is None:
            order_ok = False
            order_note = "目标包不存在"
        elif sealed_at != fw_row["verify_state"]:
            order_ok = False
            order_note = f"开写戳快照={sealed_at} ≠ 现戳={fw_row['verify_state']}"
        elif status == "写闪中" and slot["firmware_id"] != fid:
            order_ok = False
            order_note = f"槽上挂包 fw-{slot['firmware_id']} ≠ 在途单目标 fw-{fid}"
        elif status == "写闪中" and slot["write_state"] != "写闪中":
            order_ok = False
            order_note = f"在途单但槽写态={slot['write_state']}"
        else:
            order_note = "目标包存在，开写戳快照与现戳一致" + (
                "，且与在途槽同态" if status == "写闪中" else ""
            )
    else:
        order_note = "单据缺目标包或槽位"
    legs[LEG_ORDER] = {"可核": bool(order_ok), "说明": order_note}

    # 腿 3：校验屏包格（与腿 1 同函数派生，此处显式复算以保持四路独立可核）
    panel_ok, reason_panel, _ = is_eligible(conn, fid) if fid is not None else (False, "目标包缺失", None)
    legs[LEG_PANEL] = {
        "可核": bool(panel_ok),
        "说明": "包格=可入槽" if panel_ok else (reason_panel or "包格不可入槽"),
    }

    # 腿 4：事件旁读（开写事件必在；已完成单还须收口事件；均不早于单据创建）
    opened, closed = _event_times(conn, oid) if oid is not None else (None, None)
    need_close = status == "已完成"
    event_ok = opened is not None and (closed is not None or not need_close)
    event_note = "开写/收口事件齐" if need_close else "开写事件在"
    if not event_ok:
        missing = []
        if opened is None:
            missing.append("开写事件")
        if need_close and closed is None:
            missing.append("收口事件")
        event_note = "缺 " + "、".join(missing)
    else:
        if created_at and opened < created_at:
            event_ok = False
            event_note = f"开写事件 {opened} 早于单据创建 {created_at}"
        elif need_close and closed < opened:
            event_ok = False
            event_note = f"收口事件 {closed} 早于开写事件 {opened}"
        elif need_close:
            event_note = f"开写 {opened} → 收口 {closed}，不早于单据创建"
        else:
            event_note = f"开写 {opened}，不早于单据创建"
    legs[LEG_EVENT] = {"可核": bool(event_ok), "说明": event_note}

    missing = [name for name, leg in legs.items() if not leg["可核"]]
    if missing:
        return {
            "开写宣称": "已撤回",
            "宣称缺口": "开写绿无法由证据重放：" + "；".join(
                f"{name}——{legs[name]['说明']}" for name in missing
            ),
            "开写证据": legs,
        }
    return {
        "开写宣称": "已核",
        "宣称缺口": None,
        "开写证据": legs,
    }


def evaluate_success(conn: sqlite3.Connection, order_id: int) -> dict:
    """供写口在提交前算同笔宣称；找不到单按无宣称处理。"""
    order = conn.execute("SELECT * FROM flash_orders WHERE id=?", (order_id,)).fetchone()
    return evaluate(conn, order)
