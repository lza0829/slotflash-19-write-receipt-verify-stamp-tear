"""
两条「开写绿」口径的对照参考（核验用，业务代码只实现臂 1）。

臂 1（本仓实现）：证据锤——回执不得自证；宣称须由校验戳∪目标包∪包格∪事件旁读重放。
                 缺任一侧即撤回开写绿。
臂 2（仅作对照）：缺口锤——回执可先绿；戳/包格对不齐时钉「开写校验缺口」并冻结宣称。
                 入槽差额投影不得画成「可入槽」。

冲突夹具：开写已绿、戳仍未过。两臂结论相反——臂 1 退回绿，臂 2 留绿但冻结。
"""
from __future__ import annotations

import sqlite3

# 臂 1 的期望结论（写死）
ARM1 = "臂1-证据锤"
ARM2 = "臂2-缺口锤"


def arm1_evidence(legs: dict[str, dict]) -> dict:
    """臂 1：四腿全可核才算已核，否则撤回。legs 为 write_claim.evaluate 的证据明细。"""
    missing = [name for name, leg in legs.items() if not leg.get("可核")]
    if missing:
        return {"开写宣称": "已撤回", "留绿": False, "冻结宣称": False}
    return {"开写宣称": "已核", "留绿": True, "冻结宣称": False}


def arm2_gap(legs: dict[str, dict]) -> dict:
    """臂 2：只要有单据（已绿），就留绿；证据不齐则冻结宣称并钉开写校验缺口。"""
    missing = [name for name, leg in legs.items() if not leg.get("可核")]
    if missing:
        return {
            "开写宣称": "已冻结",
            "留绿": True,
            "冻结宣称": True,
            "开写校验缺口": [f"{name}——{legs[name].get('说明')}" for name in missing],
            "入槽差额投影": "不可入槽",
        }
    return {"开写宣称": "已核", "留绿": True, "冻结宣称": False}


# 冲突夹具矩阵：同一世界状态下两臂各自结论
CONFLICT_CASES = [
    # (场景, 臂1留绿, 臂2留绿, 两臂是否相反)
    ("开写已绿、戳仍未过（冲突夹具）", False, True, True),
    ("开写已绿、四路证据齐", True, True, False),
]
