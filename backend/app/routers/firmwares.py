from __future__ import annotations
from fastapi import APIRouter, HTTPException

from app.db import TxBusy, db
from app.services import verification, write_claim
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
            # 开写宣称：该包最近一笔成功态单据的证据复算（没单即无宣称）
            last = conn.execute(
                "SELECT * FROM flash_orders WHERE firmware_id=? AND status IN ('写闪中','已完成')"
                " ORDER BY id DESC LIMIT 1",
                (r["id"],),
            ).fetchone()
            if last is None:
                d["开写宣称"] = "无宣称"
                d["宣称缺口"] = None
            else:
                claim = write_claim.evaluate(conn, last)
                d["开写宣称"] = claim["开写宣称"]
                d["宣称缺口"] = claim["宣称缺口"]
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
    # 校验推进只走状态下唯一入口；不叠加任何「回执变绿」的门面层
    return _surface_pull_impl(fid)

