from __future__ import annotations
from fastapi import APIRouter

from app.db import db
from app.services import write_claim
from app.services.eligibility import is_eligible

router = APIRouter(tags=["校验屏"])

# 选定臂写死在此，读侧全部对齐这一口径
TRUTH_ARM = "臂A-固件仓物化校验戳"


def _surface_align_impl():
    with db() as conn:
        slots = conn.execute(
            """
            SELECT s.board_id, b.name AS board_name, s.slot_key, s.role, s.write_state,
                   s.boot_color, b.active_slot, s.firmware_id, f.version AS firmware_version,
                   f.verify_state AS firmware_verify_state
            FROM slots s JOIN boards b ON b.id=s.board_id
            LEFT JOIN firmwares f ON f.id=s.firmware_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        boots = conn.execute(
            "SELECT board_id, color, fail_streak, pending_slot FROM boot_chain"
        ).fetchall()
        orders = conn.execute(
            "SELECT o.id, o.board_id, o.target_slot, o.firmware_id, o.status, o.created_at,"
            " o.sealed_at, o.slot_id FROM flash_orders o ORDER BY o.id DESC LIMIT 20"
        ).fetchall()
        policy = conn.execute("SELECT mode, hold_sec FROM rollback_policy WHERE id=1").fetchone()

        # 包格：固件仓戳 + 统一资格函数，作为校验屏的一格
        packages = []
        for fw in conn.execute(
            "SELECT id, name, version, digest, verify_state, verify_progress, digest_matched "
            "FROM firmwares ORDER BY id"
        ).fetchall():
            ok, reason, _ = is_eligible(conn, fw["id"])
            last = conn.execute(
                "SELECT * FROM flash_orders WHERE firmware_id=? AND status IN ('写闪中','已完成')"
                " ORDER BY id DESC LIMIT 1",
                (fw["id"],),
            ).fetchone()
            claim_state = "无宣称"
            if last is not None:
                claim_state = write_claim.evaluate(conn, last)["开写宣称"]
            packages.append({
                "固件ID": fw["id"],
                "名称": fw["name"],
                "版本": fw["version"],
                "摘要": fw["digest"],
                "校验戳": fw["verify_state"],
                "摘要进度": fw["verify_progress"],
                "摘要相符": bool(fw["digest_matched"]),
                "入槽资格": "可入槽" if ok else "不可入槽",
                "资格口径": reason or "物化戳=已校验",
                "开写宣称": claim_state,
            })

        # 四路对读：槽上挂包 / 写闪单目标包 的资格必须与包格（同一戳）一致，否则记双账
        双账 = []
        for s in slots:
            if s["firmware_id"] is None:
                continue
            slot_ok, _, _ = is_eligible(conn, s["firmware_id"])
            pkg = next((p for p in packages if p["固件ID"] == s["firmware_id"]), None)
            pkg_ok = bool(pkg and pkg["入槽资格"] == "可入槽")
            if slot_ok != pkg_ok:
                双账.append(f"槽 {s['board_name']}/{s['slot_key']} 与包格对 fw-{s['firmware_id']} 资格分叉")
        for o in orders:
            order_ok, _, _ = is_eligible(conn, o["firmware_id"])
            pkg = next((p for p in packages if p["固件ID"] == o["firmware_id"]), None)
            pkg_ok = bool(pkg and pkg["入槽资格"] == "可入槽")
            if order_ok != pkg_ok:
                双账.append(f"写闪单 #{o['id']} 与包格对 fw-{o['firmware_id']} 资格分叉")

        # 开写证据对读：近单逐笔复算；宣称撤回即上屏告警（冲突夹具会在四路同时亮）
        近单 = []
        开写宣称告警 = []
        for o in orders:
            claim = write_claim.evaluate(conn, o)
            row = {**dict(o),
                   "开写宣称": claim["开写宣称"],
                   "宣称缺口": claim["宣称缺口"],
                   "开写证据": claim["开写证据"]}
            近单.append(row)
            if claim["开写宣称"] == "已撤回":
                开写宣称告警.append(f"写闪单 #{o['id']} 开写绿已撤回：{claim['宣称缺口']}")

        return {
            "入槽资格真源": TRUTH_ARM,
            "开写宣称口径": write_claim.CLAIM_ARM,
            "包格投影": packages,
            "闪槽投影": [dict(r) for r in slots],
            "启动链投影": [dict(r) for r in boots],
            "写闪近单": 近单,
            "回退拨": dict(policy) if policy else {},
            "双账告警": 双账,
            "开写宣称告警": 开写宣称告警,
            "对读结论": "四路同戳，无双账" if not 双账 else "检测到双账，须按选定真源核",
            "开写证据对读": "开写绿均可由四路证据重放" if not 开写宣称告警 else "存在开写绿无法重放，已撤回",
        }

@router.get("/校验")
def align_snapshot():
    return _surface_align_impl()

