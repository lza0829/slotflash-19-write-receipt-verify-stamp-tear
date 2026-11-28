import React, { useEffect, useState } from "react";
import { api } from "../api";

function lamp(role, color) {
  const cls = role === "现运行" ? "run" : color === "绿" ? "ok" : color === "红" ? "bad" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {role}/{color}
    </span>
  );
}

function bootLamp(color) {
  const cls = color === "绿" ? "ok" : color === "红" ? "bad" : color === "黄" ? "run" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {color}
    </span>
  );
}

const surfaceRead = (row) => row
export default function Align() {
  const [data, setData] = useState(null);
  useEffect(() => {
    api.align().then((r) => setData(r.data));
  }, []);
  if (!data) return <p className="muted">加载中…</p>;

  const packages = data.包格投影 || [];
  const slots = data.闪槽投影 || [];
  const boots = data.启动链投影 || [];
  const orders = data.写闪近单 || [];
  const policy = data.回退拨 || {};
  const dual = data.双账告警 || [];
  const claimWarn = data.开写宣称告警 || [];

  return (
    <div className="stack">
      <section className="panel">
        <h1>校验屏 · 四路对读</h1>
        <p className="muted">
          固件仓包格、写闪目标包、闪槽版本、本屏包格四路读侧全部对齐同一真源，禁止双账。
        </p>
        <p className="mono cyan">入槽资格真源（写死）：{data.入槽资格真源}</p>
        <p className="mono cyan">开写宣称口径（写死）：{data.开写宣称口径}</p>
        <p className={`mono ${dual.length ? "coral" : "cyan"}`}>对读结论：{data.对读结论}</p>
        <p className={`mono ${claimWarn.length ? "coral" : "cyan"}`}>开写证据对读：{data.开写证据对读}</p>
        {claimWarn.length > 0 && (
          <ul className="coral mono">
            {claimWarn.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        )}
        {dual.length > 0 && (
          <ul className="coral mono">
            {dual.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        )}
        <p className="mono">回退拨：{policy.mode || "—"} / {policy.hold_sec ?? "—"}s</p>
      </section>

      <section className="panel">
        <h2>包格（固件仓物化戳 → 入槽资格）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>包</th>
              <th>摘要</th>
              <th>校验戳</th>
              <th>进度</th>
              <th>摘要相符</th>
              <th>入槽资格</th>
              <th>开写宣称</th>
            </tr>
          </thead>
          <tbody>
            {packages.map((p) => (
              <tr key={p.固件ID}>
                <td>{p.固件ID}</td>
                <td>{p.名称}@{p.版本}</td>
                <td>{p.摘要}</td>
                <td className={p.校验戳 === "已校验" ? "cyan" : "coral"}>{p.校验戳}</td>
                <td>{p.摘要进度}%</td>
                <td>{p.摘要相符 ? "相符" : "待核"}</td>
                <td className={p.入槽资格 === "可入槽" ? "cyan" : "coral"}>{p.入槽资格}</td>
                <td className={p.开写宣称 === "已核" ? "cyan" : p.开写宣称 === "已撤回" ? "coral" : "muted"}>
                  {p.开写宣称 || "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>闪槽投影（槽上挂包须与包格同戳）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>槽</th>
              <th>角色灯</th>
              <th>挂包</th>
              <th>包戳</th>
              <th>写态</th>
              <th>板现运行</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((r) => (
              <tr key={`${r.board_id}-${r.slot_key}`}>
                <td>{r.board_name}</td>
                <td>{r.slot_key}</td>
                <td>{lamp(r.role, r.boot_color)}</td>
                <td>{r.firmware_version || "—"}</td>
                <td className={r.firmware_verify_state === "已校验" ? "cyan" : "muted"}>
                  {r.firmware_verify_state || "—"}
                </td>
                <td>{r.write_state}</td>
                <td className="cyan">{r.active_slot}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>启动链投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>启动色</th>
              <th>连败</th>
              <th>在途槽</th>
            </tr>
          </thead>
          <tbody>
            {boots.map((r) => (
              <tr key={r.board_id}>
                <td>#{r.board_id}</td>
                <td>{bootLamp(r.color)}</td>
                <td>{r.fail_streak}</td>
                <td>{r.pending_slot || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>写闪近单（目标包资格跟戳复核）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>目标槽</th>
              <th>固件ID</th>
              <th>状态</th>
              <th>开写宣称</th>
              <th>宣称缺口</th>
            </tr>
          </thead>
          <tbody>
            {orders.length === 0 ? (
              <tr>
                <td colSpan={6} className="muted">暂无近单</td>
              </tr>
            ) : (
              orders.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>#{r.board_id}</td>
                  <td>{r.target_slot}</td>
                  <td>fw-{r.firmware_id}</td>
                  <td>{r.status}</td>
                  <td className={r.开写宣称 === "已核" ? "cyan" : r.开写宣称 === "已撤回" ? "coral" : "muted"}>
                    {r.开写宣称 || "—"}
                  </td>
                  <td className="muted">{r.宣称缺口 || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
