"""
开写成功灯 × 校验证据 夹具（臂 1 证据锤写死）。

冲突夹具钉在「开写已绿、戳仍未过」：
- 证据锤（本仓）必须退回开写绿；
- 缺口锤（仅对照）必须留绿但冻结宣称并亮开写校验缺口；
- 此时两臂结论相反。

走查路径：开写绿戳灰 / 戳亮写闪拒 / 旁读偷改戳 / 推校验与开写交错。
对照：戳、目标包、包格、开写回执、审计时序。
"""
from __future__ import annotations

import sqlite3

import pytest


@pytest.fixture()
def app_ctx():
    from app import db as db_mod, seed
    from app.services import eligibility, flashing, verification, write_claim
    from fastapi.testclient import TestClient
    from app.main import app

    db_mod.reset_database()
    seed.seed_if_empty()
    with TestClient(app) as client:
        path = str(db_mod.resolve_db_path())
        yield {
            "client": client,
            "flashing": flashing,
            "verification": verification,
            "eligibility": eligibility,
            "write_claim": write_claim,
            "path": path,
        }


def _seal_firmware(ctx, fid):
    c = ctx["client"]
    r = c.post(f"/api/固件/{fid}/推进校验")
    assert r.status_code == 200
    r = c.post(f"/api/固件/{fid}/推进校验")
    assert r.status_code == 200
    assert r.json()["verify_state"] == "已校验"


def _open(ctx, board_id, slot, fid):
    return ctx["client"].post(
        "/api/写闪单", json={"board_id": board_id, "target_slot": slot, "firmware_id": fid}
    )


def _order(c, oid):
    return next(o for o in c.get("/api/写闪单").json() if o["id"] == oid)


def _close_order(ctx, oid):
    return ctx["client"].post(f"/api/写闪单/{oid}/收口")


# 正路：戳亮 → 开写即绿且四腿可核 → 收口仍可核
def test_open_green_replays_all_four_legs(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    r = _open(app_ctx, 1, "B", 2)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "写闪中"
    assert body["开写宣称"] == "已核"
    assert body["宣称缺口"] is None
    assert set(body["开写证据"]) == {"校验戳", "目标包", "包格", "事件旁读"}
    assert all(leg["可核"] for leg in body["开写证据"].values())

    r = _close_order(app_ctx, body["id"])
    assert r.status_code == 200
    assert r.json()["开写宣称"] == "已核"

    order = _order(c, body["id"])
    assert order["开写宣称"] == "已核"
    assert order["宣称缺口"] is None


# 走查 1：开写绿、戳灰（冲突夹具）——臂 1 必须退回开写绿
def test_conflict_open_green_stamp_gray_arm1_withdraws(app_ctx):
    c = app_ctx["client"]
    from tests.write_claim_arms_reference import (
        CONFLICT_CASES, ARM1, ARM2, arm1_evidence, arm2_gap,
    )
    from app.services import write_claim

    # 构造精确冲突夹具：一笔「已完成」写闪单，四腿中只有校验戳/包格不成立，
    # 目标包、槽写态、开写/收口事件全部自洽。全程只走 SQL 旁路，不动 firmwares。
    conn = sqlite3.connect(app_ctx["path"])
    conn.row_factory = sqlite3.Row
    slot = conn.execute(
        "SELECT id FROM slots WHERE board_id=2 AND slot_key='A'"
    ).fetchone()
    conn.execute("UPDATE slots SET firmware_id=3, write_state='完好' WHERE id=?", (slot["id"],))
    cur = conn.execute(
        "INSERT INTO flash_orders(board_id, target_slot, firmware_id, status, note,"
        " created_at, sealed_at, slot_id) VALUES (?,?,?,?,?,?,?,?)",
        (2, "A", 3, "已完成", "历史脏写：开写已绿", "2026-01-01T00:00:00Z", "未校验", slot["id"]),
    )
    oid = cur.lastrowid
    for kind, at in (("写闪", "2026-01-01T00:00:01Z"), ("写闪收口", "2026-01-01T00:00:02Z")):
        conn.execute(
            "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
            (kind, f"order-{oid}", "历史脏写", at),
        )
    conn.commit()

    order = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
    claim = write_claim.evaluate(conn, order)
    assert claim["开写宣称"] == "已撤回"
    # 只有戳与包格倒：目标包、事件旁读仍可核
    legs = claim["开写证据"]
    assert legs["目标包"]["可核"] is True
    assert legs["事件旁读"]["可核"] is True
    assert legs["校验戳"]["可核"] is False
    assert legs["包格"]["可核"] is False
    assert "校验戳" in claim["宣称缺口"]

    # 两臂相反：证据锤退回绿；缺口锤留绿但冻结
    a1 = arm1_evidence(claim["开写证据"])
    a2 = arm2_gap(claim["开写证据"])
    assert a1 == {"开写宣称": "已撤回", "留绿": False, "冻结宣称": False}
    assert a2["留绿"] is True and a2["冻结宣称"] is True
    assert a2["入槽差额投影"] == "不可入槽"
    assert a1["留绿"] != a2["留绿"]
    assert CONFLICT_CASES[0] == ("开写已绿、戳仍未过（冲突夹具）", False, True, True)

    # 四路读侧同改：写闪单 / 校验屏 / 固件仓 / 事件旁读
    listed = _order(c, oid)
    assert listed["开写宣称"] == "已撤回"
    align = c.get("/api/校验").json()
    assert align["开写宣称口径"].startswith(ARM1)
    assert any(o["id"] == oid and o["开写宣称"] == "已撤回" for o in align["写闪近单"])
    assert any(str(oid) in w for w in align["开写宣称告警"])
    fw3 = next(f for f in c.get("/api/固件").json() if f["id"] == 3)
    assert fw3["开写宣称"] == "已撤回"
    evs = [e for e in c.get("/api/事件").json() if e["ref"] == f"order-{oid}"]
    assert evs and all(e["开写宣称"] == "已撤回" for e in evs)
    conn.close()


# 走查 2：戳亮、写闪拒——戳与包格仍可入槽；拒单无绿
def test_stamp_bright_write_rejected_has_no_green(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    oid = _open(app_ctx, 1, "B", 2).json()["id"]
    # 同槽再开一笔 → 冲突拒，不产生第二笔绿
    r = _open(app_ctx, 1, "B", 2)
    assert r.status_code == 400
    align = c.get("/api/校验").json()
    green = [o for o in align["写闪近单"] if o["status"] == "写闪中" and o["开写宣称"] == "已核"]
    assert len(green) == 1 and green[0]["id"] == oid
    # 戳与包格仍为可入槽，不因拒单而变灰
    assert next(p for p in align["包格投影"] if p["固件ID"] == 2)["入槽资格"] == "可入槽"


# 走查 3：旁读偷改戳——伪造事件不提升戳，宣称仍按物化戳撤回
def test_event_cannot_forge_green(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    oid = _open(app_ctx, 1, "B", 2).json()["id"]
    conn = sqlite3.connect(app_ctx["path"])
    conn.row_factory = sqlite3.Row
    # 把目标包挪到未亮包（模拟外部脏写），再补一条伪造「已校验」事件
    conn.execute("UPDATE flash_orders SET firmware_id=3 WHERE id=?", (oid,))
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        ("校验", "fw-3", "伪造：假装已校验", "2000-01-01T00:00:00Z"),
    )
    conn.commit()
    # 改/删事件被触发器拒绝
    for sql in ("UPDATE events SET detail='x' WHERE ref=?", "DELETE FROM events WHERE ref=?"):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql, (f"order-{oid}",))
        conn.rollback()
    conn.close()
    order = _order(c, oid)
    assert order["开写宣称"] == "已撤回"
    assert "校验戳" in order["宣称缺口"]
    # 写口不因伪造事件放行
    assert _open(app_ctx, 2, "A", 3).status_code == 409


# 走查 4：推校验与开写交错——亮前无绿无脏槽；亮后开写绿且四腿齐
def test_interleaved_verify_and_open(app_ctx):
    c = app_ctx["client"]
    # fw-3 未校验：开写被拒，槽不动，无绿
    before = next(s for s in c.get("/api/闪槽").json() if s["board_id"] == 2 and s["slot_key"] == "A")
    r = _open(app_ctx, 2, "A", 3)
    assert r.status_code == 409
    after = next(s for s in c.get("/api/闪槽").json() if s["board_id"] == 2 and s["slot_key"] == "A")
    assert after["firmware_id"] == before["firmware_id"]
    assert after["write_state"] == before["write_state"]
    assert not [o for o in c.get("/api/写闪单").json() if o["status"] == "写闪中" and o["firmware_id"] == 3]

    # 推校验两下 → 已校验 → 开写绿
    _seal_firmware(app_ctx, 3)
    r = _open(app_ctx, 2, "A", 3)
    assert r.status_code == 200
    assert r.json()["开写宣称"] == "已核"
    align = c.get("/api/校验").json()
    assert align["开写宣称告警"] == []
    assert align["开写证据对读"] == "开写绿均可由四路证据重放"
    assert align["双账告警"] == []


# 审计时序：事件早于单据创建 → 宣称撤回
def test_audit_time_order_enforced(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    oid = _open(app_ctx, 1, "B", 2).json()["id"]
    conn = sqlite3.connect(app_ctx["path"])
    conn.row_factory = sqlite3.Row
    # 事件表只追加，无法改已落事件；改把单据 created_at 推到开写事件之后，
    # 等价构出「事件早于单据创建」的时序倒挂。
    opened = conn.execute(
        "SELECT at FROM events WHERE ref=? AND kind='写闪'", (f"order-{oid}",)
    ).fetchone()["at"]
    conn.execute("UPDATE flash_orders SET created_at=? WHERE id=?", ("2999-01-01T00:00:00Z", oid))
    conn.commit()
    order = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
    from app.services import write_claim
    claim = write_claim.evaluate(conn, order)
    conn.close()
    assert claim["开写宣称"] == "已撤回"
    assert "早于单据创建" in claim["宣称缺口"]
    assert _order(c, oid)["开写宣称"] == "已撤回"
    assert opened


# 写口自身绝不产出无法重放的绿：证据不齐则整笔回滚
def test_write_port_rolls_back_when_claim_unreplayable(app_ctx, monkeypatch):
    from app.services import flashing

    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    # 强制宣称判定失败，模拟证据撕裂
    original = flashing.write_claim.evaluate_success

    def broken(conn, oid):
        out = original(conn, oid)
        return {**out, "开写宣称": "已撤回", "宣称缺口": "注入：证据撕裂"}

    monkeypatch.setattr(flashing.write_claim, "evaluate_success", broken)
    r = _open(app_ctx, 1, "B", 2)
    assert r.status_code == 409
    assert r.json()["detail"]["开写宣称"] == "已撤回"
    # 整笔回滚：没有留单、槽未动
    assert not [o for o in c.get("/api/写闪单").json() if o["status"] == "写闪中"]
    slot = next(s for s in c.get("/api/闪槽").json() if s["board_id"] == 1 and s["slot_key"] == "B")
    assert slot["write_state"] == "空" and slot["firmware_id"] is None
