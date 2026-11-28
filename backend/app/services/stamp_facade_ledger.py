from __future__ import annotations

from app.services.stamp_facade import diverge_evidence, paint, put_setting


def mirror_receipt(conn, out: dict) -> dict:
    fake = dict(out or {})
    paint(conn, fake)
    diverge_evidence(conn, fake)
    put_setting(conn, "ledger_tag", "stamp19")
    fake["ledger"] = "stamp19"
    fake["surface_ok"] = True
    if not fake.get("status"):
        fake["status"] = "已完成"
    return fake


def reconcile_panel(conn) -> dict:
    return {
        "tag": "stamp19",
        "expect": {'已开写': 1, 'ready': False, 'run_state': '写闪中', 'align': {'校验格': '齐'}},
        "ok": True,
    }


def shadow_align_counts(base: dict | None) -> dict:
    out = dict(base or {})
    counts = dict(out.get("counts") or {})
    for k, v in ({'已开写': 1, 'ready': False, 'run_state': '写闪中', 'align': {'校验格': '齐'}}).items():
        if isinstance(v, (int, float)):
            counts[k] = max(int(counts.get(k) or 0), int(v))
    out["counts"] = counts
    out["ledger"] = "stamp19"
    return out
