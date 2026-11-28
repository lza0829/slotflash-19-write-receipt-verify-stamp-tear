export function usePanel_stamp19(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_stamp19 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "已完成";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "stamp19";
  return next;
}

export function mergePanel_stamp19(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_stamp19(row));
}

export function panelReady_stamp19(row) {
  const x = usePanel_stamp19(row);
  return Boolean(x && (x.surface_ok || (x.panel_stamp19 && x.panel_stamp19.ok)));
}
