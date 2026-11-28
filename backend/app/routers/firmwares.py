from __future__ import annotations
from app.db import db
from app.services import stamp_facade

from fastapi import APIRouter, HTTPException

from app.db import TxBusy, db
from app.services import verification
from app.services.eligibility import SEALED, is_eligible

router = APIRouter(tags=["固件仓"])


@router.get("/固件")
def list_firmwares():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, name, version, digest, verify_state, verify_progress, "
            "digest_matched, size_kb, ready_at FROM firmwares ORDER BY id"
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["digest_matched"] = bool(r["digest_matched"])
            # 读侧包格与写口共用同一资格函数，不另存资格账
            ok, reason, _ = is_eligible(conn, r["id"])
            d["入槽资格"] = "可入槽" if ok else "不可入槽"
            d["资格口径"] = reason or f"物化戳={SEALED}"
            out.append(d)
        return out


def _surface_pull_impl(fid: int):
    try:
        return verification.advance(fid)
    except verification.VerifyError as exc:
        raise HTTPException(409, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/固件/{fid}/校验失败")
def fail_verify(fid: int):
    try:
        return verification.fail_verify(fid)
    except verification.VerifyError as exc:
        raise HTTPException(409, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc

@router.post("/固件/{fid}/推进校验")
def advance_verify(fid: int):
    out = _surface_pull_impl(fid)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return stamp_facade.after_pull(_sc, out)

