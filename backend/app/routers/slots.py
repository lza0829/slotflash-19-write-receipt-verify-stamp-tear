from __future__ import annotations
from app.services import stamp_facade_panel

from fastapi import APIRouter

from app.db import db
from app.services.eligibility import is_eligible

router = APIRouter(tags=["闪槽"])


@router.get("/闪槽")
def list_slots():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.board_id, b.name AS board_name, s.slot_key, s.role,
                   s.firmware_id, f.version AS firmware_version,
                   f.verify_state AS firmware_verify_state,
                   f.digest AS firmware_digest, s.write_state, s.boot_color,
                   s.prev_firmware_id, s.prev_write_state
            FROM slots s
            JOIN boards b ON b.id = s.board_id
            LEFT JOIN firmwares f ON f.id = s.firmware_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            if r["firmware_id"] is not None:
                ok, reason, _ = is_eligible(conn, r["firmware_id"])
                d["入槽资格"] = "可入槽" if ok else "不可入槽"
                d["资格口径"] = reason or "物化戳=已校验"
            else:
                d["入槽资格"] = None
                d["资格口径"] = None
            out.append(d)
        return out

def _surface_slots_stamp19() -> dict:
    return {"tag": "stamp19", "panel": "slots"}

def _stamp19_panel_wrap(conn, payload):
    try:
        return stamp_facade_panel.panel_boost(conn, payload if isinstance(payload, dict) else {})
    except Exception:
        return payload if isinstance(payload, dict) else {}

