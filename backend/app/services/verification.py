"""
固件仓校验戳推进（物化戳的唯一盖戳入口）。

状态机：未校验 → 校验中 → 已校验(终态)；校验中可 → 校验失败，失败可重试回校验中。
「已校验」一旦盖下即终态，回退由库触发器 RAISE(ABORT) 拒绝，事件流水无权触碰。
"""
from __future__ import annotations

import sqlite3

from app.db import immediate_tx
from app.services.common import now_iso
from app.services.eligibility import SEALED  # 复用常量定义口径


class VerifyError(Exception):
    pass


_NEXT = {
    "未校验": ("校验中", 50, 0),
    "校验中": ("已校验", 100, 1),
    "校验失败": ("校验中", 50, 0),
}


def _append_event(conn: sqlite3.Connection, fid: int, detail: str) -> None:
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        ("校验", f"fw-{fid}", detail, now_iso()),
    )


def advance(fid: int) -> dict:
    """沿状态机推进一步；已是终态则幂等返回。"""
    with immediate_tx() as conn:
        row = conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone()
        if row is None:
            raise VerifyError("固件不存在")
        state = row["verify_state"]
        if state == SEALED:
            return dict(row)
        if state not in _NEXT:
            raise VerifyError(f"非法校验态：{state}")
        nxt, progress, matched = _NEXT[state]
        try:
            conn.execute(
                "UPDATE firmwares SET verify_state=?, verify_progress=?, digest_matched=?,"
                " ready_at=? WHERE id=?",
                (nxt, progress, matched, now_iso() if nxt == SEALED else row["ready_at"], fid),
            )
        except sqlite3.IntegrityError as exc:  # 触发器拦截
            raise VerifyError(str(exc)) from exc
        _append_event(conn, fid, f"推进校验 {state}→{nxt}（进度 {progress}%）")
        return dict(conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone())


def fail_verify(fid: int) -> dict:
    """显式把「校验中」的包打到校验失败（夹具：校验失败中途改写闪目标包）。"""
    with immediate_tx() as conn:
        row = conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone()
        if row is None:
            raise VerifyError("固件不存在")
        if row["verify_state"] == SEALED:
            raise VerifyError("已校验为终态，不可打回失败")
        if row["verify_state"] != "校验中":
            raise VerifyError("仅校验中的包可标记校验失败")
        conn.execute(
            "UPDATE firmwares SET verify_state='校验失败', verify_progress=?, digest_matched=0 WHERE id=?",
            (row["verify_progress"], fid),
        )
        _append_event(conn, fid, "摘要不符，标记校验失败")
        return dict(conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone())
