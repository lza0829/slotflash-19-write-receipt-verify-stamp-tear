"""
入槽资格真源夹具（臂 A 写死实现）。

覆盖：
1. 先推校验再开写
2. 先开写再推校验（戳未亮先拒，亮后放行）
3. 双人并发推进与开单（单写者事务串行）
4. 半截脏资格回滚
5. 校验失败中途改写闪目标包
6. 写闪回滚后校验戳不回退
另含：流水偷改戳防御、终态回退防御、四路读侧无双账、两条路由臂拆开核。
"""
from __future__ import annotations

import sqlite3
import threading

import pytest


@pytest.fixture()
def app_ctx():
    from app import db as db_mod, seed
    from app.services import eligibility, flashing, verification
    from fastapi.testclient import TestClient
    from app.main import app

    # 每个用例在同一会话库上重建空 schema 并重新播种
    db_mod.reset_database()
    seed.seed_if_empty()
    with TestClient(app) as client:
        yield {
            "client": client,
            "flashing": flashing,
            "verification": verification,
            "eligibility": eligibility,
            "path": str(db_mod.resolve_db_path()),
        }


def _seal_firmware(ctx, fid):
    """把一个包从未校验推进到已校验（校验中 → 已校验）。"""
    c = ctx["client"]
    r = c.post(f"/api/固件/{fid}/推进校验")
    assert r.status_code == 200
    r = c.post(f"/api/固件/{fid}/推进校验")
    assert r.status_code == 200
    assert r.json()["verify_state"] == "已校验"


def _slot(c, board_id, slot_key):
    """闪槽端点按板返回 A/B，必须用 (板,槽) 复合键取，不能只按槽键。"""
    return next(
        s for s in c.get("/api/闪槽").json()
        if s["board_id"] == board_id and s["slot_key"] == slot_key
    )


# 1) 先推校验再开写：戳亮 → 开写放行 → 收口 → 槽版本更新
def test_verify_then_open(app_ctx):
    c = app_ctx["client"]
    # fw-2 初始校验中，先盖戳
    r = c.post("/api/固件/2/推进校验")
    assert r.json()["verify_state"] == "已校验"
    r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    assert r.status_code == 200
    assert r.json()["status"] == "写闪中"
    oid = r.json()["id"]
    r = c.post(f"/api/写闪单/{oid}/收口")
    assert r.json()["status"] == "已完成"
    slot = _slot(c, 1, "B")
    assert slot["firmware_id"] == 2
    assert slot["write_state"] == "完好"
    assert slot["入槽资格"] == "可入槽"


# 2) 先开写再推校验：戳未亮先拒（留拒单、槽不动），盖戳后同目标放行
def test_open_before_verify_rejected_then_allowed(app_ctx):
    c = app_ctx["client"]
    before = _slot(c, 1, "B")
    r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    assert r.status_code == 409
    body = r.json()["detail"]
    assert "物化校验戳未亮" in body["拒绝原因"]
    assert body["拒单号"] is not None
    # 槽位一字未动，无脏资格
    after = _slot(c, 1, "B")
    assert after["firmware_id"] == before["firmware_id"]
    assert after["write_state"] == before["write_state"]
    # 拒单留痕
    orders = c.get("/api/写闪单").json()
    rej = next(o for o in orders if o["id"] == body["拒单号"])
    assert rej["status"] == "已拒单"
    # 盖戳后放行
    r = c.post("/api/固件/2/推进校验")
    assert r.json()["verify_state"] == "已校验"
    r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    assert r.status_code == 200


# 3) 双人并发推进与开单：同槽并发开单只允许一笔，另一笔冲突，无脏槽
def test_concurrent_open_same_slot(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    results = []

    def worker():
        r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
        results.append((r.status_code, r.json() if r.status_code == 200 else r.json().get("detail")))

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t2.start(); t1.join(); t2.join()
    codes = sorted(code for code, _ in results)
    # 一笔成（200），另一笔冲突：忙单检查 400 或拿锁失败 409 都算合法，关键是绝不双开
    assert codes[0] == 200 and codes[1] in (400, 409), codes
    # 只挂一张在途单
    inflight = [o for o in c.get("/api/写闪单").json() if o["status"] == "写闪中"]
    assert len(inflight) == 1
    slot = _slot(c, 1, "B")
    assert slot["write_state"] == "写闪中"
    assert slot["firmware_id"] == 2


# 3b) 并发「一个推校验、一个开写」：亮前的开写必拒，亮后开写可成，最终状态自洽
def test_concurrent_verify_and_open(app_ctx):
    c = app_ctx["client"]
    barrier = threading.Barrier(2)
    outcomes = []

    def verifier():
        barrier.wait()
        # fw-3 未校验 → 校验中 → 已校验
        c.post("/api/固件/3/推进校验")
        r = c.post("/api/固件/3/推进校验")
        outcomes.append(("seal", r.json()["verify_state"]))

    def writer():
        barrier.wait()
        r = c.post("/api/写闪单", json={"board_id": 2, "target_slot": "A", "firmware_id": 3})
        outcomes.append(("write", r.status_code))

    t1 = threading.Thread(target=verifier)
    t2 = threading.Thread(target=writer)
    t1.start(); t2.start(); t1.join(); t2.join()
    seal = next(v for k, v in outcomes if k == "seal")
    assert seal == "已校验"
    # 写者要么在亮前被 409 拒，要么在亮后 200 成；两种都合法，但库必须自洽
    write_code = next(v for k, v in outcomes if k == "write")
    assert write_code in (200, 409)
    if write_code == 409:
        # 再开一次必成
        assert c.post("/api/写闪单", json={"board_id": 2, "target_slot": "A", "firmware_id": 3}).status_code == 200
    align = c.get("/api/校验").json()
    assert align["双账告警"] == []


# 4) 半截脏资格回滚：开写后回滚，槽位按快照复原，不留脏
def test_half_done_rollback_restores_slot(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    slot_before = _slot(c, 1, "B")
    r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    oid = r.json()["id"]
    mid = _slot(c, 1, "B")
    assert mid["write_state"] == "写闪中" and mid["firmware_id"] == 2
    r = c.post(f"/api/写闪单/{oid}/回滚")
    assert r.json()["status"] == "已回滚"
    slot_after = _slot(c, 1, "B")
    assert slot_after["firmware_id"] == slot_before["firmware_id"]
    assert slot_after["write_state"] == slot_before["write_state"]
    assert slot_after["role"] == slot_before["role"]
    assert slot_after["write_state"] != "脏"


# 5) 校验失败中途改写闪目标包：在途单改挂未亮包被拒；改挂另一个亮戳包成功
def test_retarget_mid_flash(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)  # fw-2 亮
    r = c.post("/api/写闪单", json={"board_id": 3, "target_slot": "B", "firmware_id": 2})
    oid = r.json()["id"]
    # 把 fw-3 推到校验中再打失败
    c.post("/api/固件/3/推进校验")
    r = c.post("/api/固件/3/校验失败")
    assert r.json()["verify_state"] == "校验失败"
    # 在途单改挂失败包 → 整笔不动
    r = c.post(f"/api/写闪单/{oid}/改目标包", json={"firmware_id": 3})
    assert r.status_code == 409
    order = next(o for o in c.get("/api/写闪单").json() if o["id"] == oid)
    assert order["firmware_id"] == 2
    slot = _slot(c, 3, "B")
    assert slot["firmware_id"] == 2
    # 改挂另一个本来就亮的 fw-1 → 成功
    r = c.post(f"/api/写闪单/{oid}/改目标包", json={"firmware_id": 1})
    assert r.status_code == 200
    assert r.json()["firmware_id"] == 1
    slot = _slot(c, 3, "B")
    assert slot["firmware_id"] == 1


# 6) 写闪回滚后校验戳不回退：戳属固件仓，不在写闪事务内
def test_rollback_does_not_unseal(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    oid = r.json()["id"]
    c.post(f"/api/写闪单/{oid}/回滚")
    fw = next(f for f in c.get("/api/固件").json() if f["id"] == 2)
    assert fw["verify_state"] == "已校验"
    assert fw["verify_progress"] == 100 and fw["digest_matched"] is True
    # 终态再推一次幂等，不回退
    r = c.post("/api/固件/2/推进校验")
    assert r.json()["verify_state"] == "已校验"


# 4b) 半截失败整笔回滚：事务中途抛任意异常，已占的槽与已挂的单一律不留痕
def test_atomic_tx_rolls_back_everything_on_mid_failure(app_ctx):
    from contextlib import contextmanager
    from app import db as db_mod
    from app.services import flashing

    class Boom(Exception):
        pass

    _seal_firmware(app_ctx, 2)
    c = app_ctx["client"]
    slot_before = _slot(c, 1, "B")
    oid = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2}).json()["id"]

    # 在服务层把写事务换成「改完单据/槽后炸掉」的半截事务
    @contextmanager
    def boom_tx():
        with db_mod.immediate_tx() as conn:
            conn.execute("UPDATE flash_orders SET status='已完成' WHERE id=?", (oid,))
            conn.execute(
                "UPDATE slots SET write_state='完好' WHERE board_id=1 AND slot_key='B'"
            )
            raise Boom("半截故障")

    original = flashing.immediate_tx
    flashing.immediate_tx = boom_tx
    try:
        with pytest.raises(Boom):
            flashing.close_order(oid)
    finally:
        flashing.immediate_tx = original

    # 半截改动全撤：单据仍写闪中、槽仍写闪中
    order = next(o for o in c.get("/api/写闪单").json() if o["id"] == oid)
    assert order["status"] == "写闪中"
    slot = _slot(c, 1, "B")
    assert slot["write_state"] == "写闪中" and slot["firmware_id"] == 2
    # 正常事务仍可收口，连接状态未被污染
    assert c.post(f"/api/写闪单/{oid}/收口").json()["status"] == "已完成"
    assert _slot(c, 1, "B")["write_state"] == "完好"
    assert slot_before is not None


# 防御 1：事件流水无权改戳——直接 UPDATE 已校验固件被触发器拒绝
def test_event_cannot_rewrite_stamp(app_ctx):
    conn = sqlite3.connect(app_ctx["path"])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE firmwares SET verify_state='校验中' WHERE id=1")
    conn.rollback()
    # 事件表只追加
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE events SET detail='x' WHERE id=1")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM events WHERE id=1")
    conn.close()
    fw = next(f for f in app_ctx["client"].get("/api/固件").json() if f["id"] == 1)
    assert fw["verify_state"] == "已校验"


# 防御 2：即便伪造一条「已校验」事件，资格仍只认戳（流水偷改无效）
def test_forged_event_does_not_grant(app_ctx):
    c = app_ctx["client"]
    conn = sqlite3.connect(app_ctx["path"])
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        ("校验", "fw-3", "伪造：假装已校验", "2026-01-01T00:00:00Z"),
    )
    conn.commit(); conn.close()
    r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 3})
    assert r.status_code == 409
    fw = next(f for f in c.get("/api/固件").json() if f["id"] == 3)
    assert fw["入槽资格"] == "不可入槽"


# 四路读侧对读：固件仓/写闪单/闪槽/校验屏对同一包给同一资格，无双账
def test_four_readsides_one_ledger(app_ctx):
    c = app_ctx["client"]
    _seal_firmware(app_ctx, 2)
    r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2})
    oid = r.json()["id"]
    c.post(f"/api/写闪单/{oid}/收口")

    fw = next(f for f in c.get("/api/固件").json() if f["id"] == 2)
    order = next(o for o in c.get("/api/写闪单").json() if o["id"] == oid)
    slot = next(s for s in c.get("/api/闪槽").json() if s["board_id"] == 1 and s["slot_key"] == "B")
    align = c.get("/api/校验").json()
    pkg = next(p for p in align["包格投影"] if p["固件ID"] == 2)

    assert fw["入槽资格"] == "可入槽"
    assert order["当前入槽资格"] == "可入槽"
    assert slot["入槽资格"] == "可入槽"
    assert pkg["入槽资格"] == "可入槽"
    assert align["入槽资格真源"] == "臂A-固件仓物化校验戳"
    assert align["双账告警"] == []
    assert align["对读结论"] == "四路同戳，无双账"


# 两条路由臂拆开核：同世界状态下两臂给各自矩阵结论，且服务行为与臂 A 一致
def test_route_arms_divergence_separately(app_ctx):
    c = app_ctx["client"]
    from tests.route_arms_reference import arm_a_stamp, arm_b_event_chain, DIVERGENCE_CASES

    _seal_firmware(app_ctx, 2)  # fw-2 戳亮，无写闪历史
    conn = sqlite3.connect(app_ctx["path"])
    conn.row_factory = sqlite3.Row

    # 场景1：戳亮无历史 → A 真 B 假
    assert arm_a_stamp(conn, 2) is True
    assert arm_b_event_chain(conn, 2) is False
    # 服务端跟臂 A：放行
    assert c.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2}).status_code == 200

    # 造一条已完成写闪给 fw-3（戳未亮）→ A 假 B 真（臂 B 会被流水带跑，正是要防的）
    conn.execute(
        "INSERT INTO flash_orders(board_id, target_slot, firmware_id, status, note, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (2, "A", 3, "已完成", "手工注入历史链", "2026-01-01T00:00:00Z"),
    )
    conn.commit()
    assert arm_a_stamp(conn, 3) is False
    assert arm_b_event_chain(conn, 3) is True
    # 服务端仍只跟臂 A：拒
    r = c.post("/api/写闪单", json={"board_id": 2, "target_slot": "A", "firmware_id": 3})
    assert r.status_code == 409
    conn.close()

    # 矩阵条数齐全（防止偷偷删分歧用例）
    assert len(DIVERGENCE_CASES) == 5
