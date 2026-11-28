import React, { useEffect, useState } from "react";
import { api } from "../api";

function claimCell(r) {
  if (!r.开写宣称 || r.开写宣称 === "无宣称") return <span className="muted">—</span>;
  if (r.开写宣称 === "已核") return <span className="cyan">已核（四路证据可重放）</span>;
  return <span className="coral">已撤回</span>;
}

export default function Orders() {
  const [rows, setRows] = useState([]);
  const [boards, setBoards] = useState([]);
  const [fws, setFws] = useState([]);
  const [boardId, setBoardId] = useState(1);
  const [slot, setSlot] = useState("B");
  const [fwId, setFwId] = useState(1);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = () => {
    api.orders().then((r) => setRows(r.data));
    api.boards().then((r) => {
      setBoards(r.data);
      if (r.data[0]) setBoardId(r.data[0].id);
    });
    api.firmwares().then((r) => {
      setFws(r.data);
      if (r.data[0]) setFwId(r.data[0].id);
    });
  };
  useEffect(() => {
    load();
  }, []);

  const run = (p, okText) =>
    p.then((r) => {
      if (r.ok) {
        setErr("");
        setMsg(okText);
      } else {
        setMsg("");
        setErr(JSON.stringify(r.data?.detail ?? r.data));
      }
      load();
    });

  const retarget = (id) => {
    const pick = window.prompt("改挂到哪个固件 ID（须已盖已校验戳）？");
    if (!pick) return;
    run(api.retargetOrder(id, Number(pick)), `单 #${id} 已改目标包`);
  };

  return (
    <div className="stack">
      <section className="panel">
        <h1>写闪单 · 写口当场跟戳裁决</h1>
        <p className="muted">
          开写即在同一事务内按固件仓物化戳裁决入槽资格：戳未亮整笔拒单、槽位一字不动；半截失败可整笔回滚，戳不回退。
          开写绿不是灯，而是四路证据（校验戳∪目标包∪包格∪事件旁读）当场复算的结论；缺任一侧该笔宣称即撤回。
        </p>
        <div className="row">
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
          <select value={slot} onChange={(e) => setSlot(e.target.value)}>
            <option value="A">槽 A</option>
            <option value="B">槽 B</option>
          </select>
          <select value={fwId} onChange={(e) => setFwId(Number(e.target.value))}>
            {fws.map((f) => (
              <option key={f.id} value={f.id}>
                {f.version}（{f.verify_state}）
              </option>
            ))}
          </select>
          <button
            className="btn"
            onClick={() =>
              api
                .createOrder({ board_id: boardId, target_slot: slot, firmware_id: fwId })
                .then((r) => {
                  if (r.ok) {
                    const claim = r.data?.开写宣称;
                    setErr("");
                    setMsg(
                      claim === "已核"
                        ? `开写 #${r.data.id}：宣称已由四路证据核过`
                        : `开写 #${r.data?.id ?? ""} 未获绿：${r.data?.宣称缺口 || claim || "证据不齐"}`
                    );
                  } else {
                    const detail = r.data?.detail ?? r.data;
                    setMsg("");
                    setErr(
                      typeof detail === "object"
                        ? detail.宣称缺口 || detail.拒绝原因 || JSON.stringify(detail)
                        : String(detail)
                    );
                  }
                  load();
                })
            }
          >
            开写闪
          </button>
        </div>
        {msg && <p className="mono cyan">{msg}</p>}
        {err && <p className="mono coral">写口拒绝/冲突：{err}</p>}
      </section>
      <section className="panel">
        <h2>单据（含拒单留痕与当前资格复核）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>槽</th>
              <th>目标包</th>
              <th>状态</th>
              <th>开写戳快照</th>
              <th>当前资格</th>
              <th>开写宣称</th>
              <th>拒因/备注</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.board_name}</td>
                <td>{r.target_slot}</td>
                <td>{r.firmware_version}</td>
                <td className={r.status === "已拒单" || r.status === "已回滚" ? "coral" : "cyan"}>
                  {r.status}
                </td>
                <td>{r.sealed_at || "—"}</td>
                <td className={r.当前入槽资格 === "可入槽" ? "cyan" : "coral"}>{r.当前入槽资格}</td>
                <td title={r.宣称缺口 || "四路证据：校验戳∪目标包∪包格∪事件旁读"}>{claimCell(r)}</td>
                <td className="muted">{r.宣称缺口 || r.reject_reason || r.note || "—"}</td>
                <td>
                  {r.status === "写闪中" && (
                    <div className="row">
                      <button className="btn" onClick={() => run(api.closeOrder(r.id), `单 #${r.id} 已收口`)}>
                        收口
                      </button>
                      <button className="btn danger" onClick={() => run(api.rollbackOrder(r.id), `单 #${r.id} 已回滚`)}>
                        回滚
                      </button>
                      <button className="btn" onClick={() => retarget(r.id)}>
                        改目标包
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
