# 槽闪后端 · 入槽资格真源（臂 A 写死）

## 一句话口径

入槽资格全局只认**固件仓物化校验戳** `firmwares.verify_state='已校验'`：

- 写闪口与校验屏都跟这枚戳；
- 事件流水 `events` 仅作附件，只追加、不可改删，无权反推或偷改戳；
- 不实现「写闪单事件链重放」那套，禁止两套资格长期并存。

决策依据与两条路由臂的分歧结论见 `../docs/入槽资格真源决策.md`。

## 开写成功灯口径（臂 1 证据锤，写死）

「开写已绿」不得由回执 / 面板 / settings 自证，必须由四路证据同屏重放：
固件仓校验戳 ∪ 写闪目标包 ∪ 校验屏包格 ∪ 事件旁读。缺任一侧该笔宣称即撤回，
四路读侧同改，禁止只改开写灯文案。决策与两臂对照见 `../docs/开写成功灯与校验证据决策.md`。

| 关注点 | 位置 | 保证 |
| --- | --- | --- |
| 宣称复算唯一函数 | `app/services/write_claim.py::evaluate` | 只读四路证据，不落表、不另存账 |
| 写口拦截 | `app/services/flashing.py` | 开写/收口/改包提交前复算；不齐整笔回滚 |
| 四路读侧 | `app/routers/{orders,firmwares,align,settings}.py` | 同一函数复算，同显 `开写宣称` / `宣称缺口` |

## 关键落点

| 关注点 | 位置 | 保证 |
| --- | --- | --- |
| 资格唯一函数 | `app/services/eligibility.py::is_eligible` | 只读物化戳，全仓写口与四路读侧共用 |
| 写闪事务 | `app/services/flashing.py` | 开写/收口/回滚/改包都在 `immediate_tx()` 单写者事务内 |
| 戳状态机 | `app/services/verification.py` | 未校验→校验中→已校验(终态)，校验中可打失败 |
| 库级硬约束 | `app/db.py` 触发器 | 终态不可回退、残缺戳不可盖、事件表禁改删 |
| 四路对读 | `app/routers/align.py` | 包格/槽/单同戳派生，分叉即进 `双账告警` |

事务语义：校验推进与写闪成败同事务，半截抛异常整笔回滚（见 `test_atomic_tx_rolls_back_everything_on_mid_failure`）；
固件仓戳不在写闪事务内，写闪回滚不回退戳。资格不过时拒单留痕随事务提交，再向写口返回 409。

## 运行

```bash
pip install -r requirements.txt
SLOTFLASH_DB=/data/slotflash.db uvicorn app.main:app --host 0.0.0.0 --port 12200
```

## 测试

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -v
```

夹具覆盖：先校验后开写、先开写后校验、双人并发推进/开单、半截脏资格回滚、
校验失败中途改目标包、写闪回滚后戳不回退、流水偷改戳防御、四路无双账、两条路由臂拆开核。
