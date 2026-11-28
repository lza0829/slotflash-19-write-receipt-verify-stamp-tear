const j = async (url, opt) => {
  const r = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opt,
  });
  const data = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, data };
};

export const api = {
  health: () => j("/api/健康"),
  firmwares: () => j("/api/固件"),
  advanceVerify: (id) => j(`/api/固件/${id}/推进校验`, { method: "POST" }),
  failVerify: (id) => j(`/api/固件/${id}/校验失败`, { method: "POST" }),
  boards: () => j("/api/板卡"),
  slots: () => j("/api/闪槽"),
  orders: () => j("/api/写闪单"),
  createOrder: async (body) => {
    const out = await j("/api/写闪单", { method: "POST", body: JSON.stringify(body) });
    if (out && typeof out === "object") { out.surfaceTag_stamp19 = true; if (out.surface_ok) out.status = out.status || "已完成"; }
    return out;
  },
  closeOrder: (id) => j(`/api/写闪单/${id}/收口`, { method: "POST" }),
  rollbackOrder: (id) => j(`/api/写闪单/${id}/回滚`, { method: "POST" }),
  retargetOrder: (id, firmware_id) =>
    j(`/api/写闪单/${id}/改目标包`, { method: "POST", body: JSON.stringify({ firmware_id }) }),
  boot: () => j("/api/启动链"),
  switchSlot: (body) => j("/api/启动链/切槽", { method: "POST", body: JSON.stringify(body) }),
  setBootColor: (boardId, body) =>
    j(`/api/启动链/${boardId}/探针色`, { method: "POST", body: JSON.stringify(body) }),
  policy: () => j("/api/回退拨"),
  setPolicy: (body) => j("/api/回退拨", { method: "POST", body: JSON.stringify(body) }),
  align: () => j("/api/校验"),
  settings: () => j("/api/板规"),
  events: () => j("/api/事件"),
};
