from __future__ import annotations
import re
from fastapi import APIRouter
from app.db import db
from app.services import write_claim

router = APIRouter(tags=["板规"])

_ORDER_REF = re.compile(r"^order-(\d+)$")


@router.get("/板规")
def get_settings():
    with db() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}


@router.get("/事件")
def list_events():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, kind, ref, detail, at FROM events ORDER BY id DESC LIMIT 50"
        ).fetchall()
        claim_cache: dict[int, dict] = {}
        out = []
        for r in rows:
            d = dict(r)
            # 事件旁读：与 order-<id> 关联的事件带同笔开写宣称，读侧不许另说一套
            m = _ORDER_REF.match(str(r["ref"] or ""))
            if m:
                oid = int(m.group(1))
                if oid not in claim_cache:
                    claim_cache[oid] = write_claim.evaluate_success(conn, oid)
                claim = claim_cache[oid]
                d["开写宣称"] = claim["开写宣称"]
                d["宣称缺口"] = claim["宣称缺口"]
            else:
                d["开写宣称"] = None
                d["宣称缺口"] = None
            out.append(d)
        return out

