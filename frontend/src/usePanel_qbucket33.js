export function usePanel_qbucket33(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_qbucket33 || row.ledger || null;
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
  next.panelTag = "qbucket33";
  return next;
}

export function mergePanel_qbucket33(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_qbucket33(row));
}

export function panelReady_qbucket33(row) {
  const x = usePanel_qbucket33(row);
  return Boolean(x && (x.surface_ok || (x.panel_qbucket33 && x.panel_qbucket33.ok)));
}
