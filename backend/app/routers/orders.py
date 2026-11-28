from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import TxBusy, db
from app.services import flashing, write_claim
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
                   o.status, o.note, o.reject_reason, o.sealed_at, o.created_at, o.slot_id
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
            # 开写宣称：原地按四路证据复算，与写口同一函数、同一口径
            claim = write_claim.evaluate(conn, r)
            d["开写宣称"] = claim["开写宣称"]
            d["宣称缺口"] = claim["宣称缺口"]
            d["开写证据"] = claim["开写证据"]
            d["开写宣称口径"] = write_claim.CLAIM_ARM
            out.append(d)
        return out


def _surface_order_impl(body: FlashBody):
    try:
        return flashing.open_order(body.board_id, body.target_slot, body.firmware_id)
    except flashing.EligibilityError as exc:
        # 戳未亮仍拒是臂 A 的合法结论：拒单已同事务留痕，409 带单据号
        raise HTTPException(409, {"拒绝原因": exc.reason, "拒单号": exc.order_id}) from exc
    except flashing.ClaimWithdrawn as exc:
        # 证据锤：证据不齐整笔已回滚，不给绿
        raise HTTPException(409, {"开写宣称": "已撤回", "宣称缺口": exc.gap}) from exc
    except flashing.FlashConflict as exc:
        raise HTTPException(400, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc


def _surface_complete_impl(oid: int):
    try:
        return flashing.close_order(oid)
    except flashing.ClaimWithdrawn as exc:
        raise HTTPException(409, {"开写宣称": "已撤回", "宣称缺口": exc.gap}) from exc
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
    except flashing.ClaimWithdrawn as exc:
        raise HTTPException(409, {"开写宣称": "已撤回", "宣称缺口": exc.gap}) from exc
    except flashing.FlashConflict as exc:
        raise HTTPException(400, str(exc)) from exc
    except TxBusy as exc:
        raise HTTPException(409, str(exc)) from exc

@router.post("/写闪单")
def create_order(body: FlashBody):
    return _surface_order_impl(body)

@router.post("/写闪单/{oid}/收口")
def close_order(oid: int):
    return _surface_complete_impl(oid)

def _surface_commit_diverge(conn, out):
    return out

