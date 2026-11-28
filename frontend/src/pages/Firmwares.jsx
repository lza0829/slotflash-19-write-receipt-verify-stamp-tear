import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Firmwares() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  const load = () =>
    api.firmwares().then((r) => {
      setRows(r.data);
      setErr("");
    });
  useEffect(() => {
    load();
  }, []);

  const act = (p) => p.then((r) => (r.ok ? load() : setErr(JSON.stringify(r.data?.detail ?? r.data))));

  return (
    <div className="stack">
      <div className="hero-strip">
        <section className="panel">
          <h1>固件仓 · 入槽资格真源</h1>
          <p className="muted">
            物化校验戳是入槽资格的唯一真源（臂 A 写死）。只刷进度条不盖戳，写口照样拒；事件流水仅作附件，无权改戳。
            开写宣称（证据锤）不是灯：须由校验戳∪目标包∪包格∪事件旁读四路当场重放，缺任一侧即撤回。
          </p>
        </section>
        <section className="panel">
          <h2 className="cyan">戳状态机</h2>
          <p className="mono muted">未校验 → 校验中 → 已校验(终态, 不可回退)；校验中可打校验失败</p>
        </section>
      </div>
      {err && <section className="panel coral mono">写口裁决：{err}</section>}
      <section className="panel">
        <h2>包列表（点开即见戳 / 摘要进度 / 入槽资格）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>名称</th>
              <th>版本</th>
              <th>摘要</th>
              <th>物化校验戳</th>
              <th>摘要进度</th>
              <th>摘要相符</th>
              <th>入槽资格</th>
              <th>开写宣称</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.name}</td>
                <td>{r.version}</td>
                <td>{r.digest}</td>
                <td className={r.verify_state === "已校验" ? "cyan" : "coral"}>{r.verify_state}</td>
                <td>
                  <div className="bar"><i style={{ width: `${r.verify_progress}%` }} /></div>
                  <span className="muted">{r.verify_progress}%</span>
                </td>
                <td>{r.digest_matched ? "相符" : "待核"}</td>
                <td className={r.入槽资格 === "可入槽" ? "cyan" : "coral"}>{r.入槽资格}</td>
                <td
                  className={r.开写宣称 === "已核" ? "cyan" : r.开写宣称 === "已撤回" ? "coral" : "muted"}
                  title={r.宣称缺口 || "开写宣称须由四路证据重放"}
                >
                  {r.开写宣称 || "—"}
                </td>
                <td>
                  <div className="row">
                    <button className="btn" onClick={() => act(api.advanceVerify(r.id))}>
                      推进校验
                    </button>
                    {r.verify_state === "校验中" && (
                      <button className="btn danger" onClick={() => act(api.failVerify(r.id))}>
                        标记失败
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mono muted">资格口径：{rows[0]?.资格口径} —— 四路读侧与写口共用同一资格函数。</p>
      </section>
    </div>
  );
}
