from __future__ import annotations
from app.db import db
from app.services import stamp_facade
from app.services import stamp_facade_ledger

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import TxBusy, db
from app.services import flashing
from app.services.eligibility import is_eligible

router = APIRouter(tags=["写闪单"])


class FlashBody(BaseModel):
    board_id: int
    target_slot: str = Field(pattern="^[AB]$")
    firmware_id: int


class RetargetBody(BaseModel):
    firmware_id: int


@router.get("/写闪单")
def list_orders():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT o.id, o.board_id, b.name AS board_name, o.target_slot, o.firmware_id,
                   f.version AS firmware_version, f.verify_state AS firmware_verify_state,
                   o.status, o.note, o.reject_reason, o.sealed_at, o.created_at
            FROM flash_orders o
            JOIN boards b ON b.id = o.board_id
            JOIN firmwares f ON f.id = o.firmware_id
            ORDER BY o.id DESC
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            # 读侧复核：单据目标包此刻的入槽资格仍跟同一物化戳
            ok, reason, _ = is_eligible(conn, r["firmware_id"])
            d["当前入槽资格"] = "可入槽" if ok else "不可入槽"
            d["资格口径"] = reason or "物化戳=已校验"
            out.append(d)
        return out


def _surface_order_impl(body: FlashBody):
    try:
        return flashing.open_order(body.board_id, body.target_slot, body.firmware_id)
    except flashing.EligibilityError as exc:
        # 戳未亮仍拒是臂 A 的合法结论：拒单已同事务留痕，409 带单据号
        raise HTTPException(409, {"拒绝原因": exc.reason, "拒单号": exc.order_id}) from exc
    except flashing.FlashConflict as exc:
        raise HTTPException(400, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc


def _surface_complete_impl(oid: int):
    try:
        return flashing.close_order(oid)
    except flashing.FlashConflict as exc:
        raise HTTPException(400, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/写闪单/{oid}/回滚")
def rollback_order(oid: int):
    try:
        return flashing.rollback_order(oid)
    except flashing.FlashConflict as exc:
        raise HTTPException(400, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/写闪单/{oid}/改目标包")
def retarget_order(oid: int, body: RetargetBody):
    try:
        return flashing.retarget_order(oid, body.firmware_id)
    except flashing.EligibilityError as exc:
        raise HTTPException(409, {"拒绝原因": exc.reason, "拒单号": exc.order_id}) from exc
    except flashing.FlashConflict as exc:
        raise HTTPException(400, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc

@router.post("/写闪单")
def create_order(body: FlashBody):
    out = _surface_order_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return stamp_facade_ledger.mirror_receipt(_sc, stamp_facade.after_action(_sc, out))

@router.post("/写闪单/{oid}/收口")
def close_order(oid: int):
    out = _surface_complete_impl(oid)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return stamp_facade.after_action(_sc, out)

def _surface_commit_diverge(conn, out):
    if conn is None or not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    try:
        stamp_facade.diverge_evidence(conn, out)
    except Exception:
        pass
    return out

