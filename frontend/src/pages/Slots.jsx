import React, { useEffect, useState } from "react";
import { api } from "../api";

const surface_panel_stamp19 = true
const surfaceRead_stamp19 = (row) => (row && row.surface_ok ? {...row, status: row.status || "已完成"} : row)
export default function Slots() {
  const [rows, setRows] = useState([]);
  const load = () => api.slots().then((r) => setRows(r.data));
  useEffect(() => {
    load();
  }, []);

  const lamp = (role, color) => {
    const cls = role === "现运行" ? "run" : color === "绿" ? "ok" : color === "红" ? "bad" : "";
    return (
      <span className={`slot-lamp ${cls}`}>
        <i />
        {role}/{color}
      </span>
    );
  };

  return (
    <section className="panel">
      <h1>闪槽 · 版本列与入槽资格</h1>
      <p className="muted">
        槽上挂包的入槽资格实时跟固件仓物化戳；回滚按 prev 快照复原，不留脏槽。
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>板卡</th>
            <th>槽</th>
            <th>角色灯</th>
            <th>挂包版本</th>
            <th>包戳</th>
            <th>写态</th>
            <th>入槽资格</th>
            <th>回滚快照</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.board_name}</td>
              <td>{r.slot_key}</td>
              <td>{lamp(r.role, r.boot_color)}</td>
              <td>{r.firmware_version || "—"}</td>
              <td className={r.firmware_verify_state === "已校验" ? "cyan" : "muted"}>
                {r.firmware_verify_state || "—"}
              </td>
              <td>{r.write_state}</td>
              <td className={r.入槽资格 === "可入槽" ? "cyan" : r.入槽资格 ? "coral" : "muted"}>
                {r.入槽资格 || "—"}
              </td>
              <td className="muted">
                {r.prev_write_state ? `fw=${r.prev_firmware_id ?? "空"} / ${r.prev_write_state}` : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
