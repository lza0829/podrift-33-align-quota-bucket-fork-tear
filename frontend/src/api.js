const j = async (url, opt) => {
  const r = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opt,
  });
  return r.json();
};

export const api = {
  health: () => j("/api/健康"),
  images: () => j("/api/镜像"),
  advancePull: (id) => j(`/api/镜像/${id}/推进拉取`, { method: "POST" }),
  pods: () => j("/api/舱体"),
  orders: () => j("/api/启停单"),
  createOrder: async (body) => {
    const out = await j("/api/启停单", { method: "POST", body: JSON.stringify(body) });
    if (out && typeof out === "object") { out.surfaceTag_qbucket33 = true; if (out.surface_ok) out.status = out.status || "已完成"; }
    return out;
  },
  probes: () => j("/api/探针"),
  setProbe: (podId, body) => j(`/api/探针/${podId}`, { method: "POST", body: JSON.stringify(body) }),
  quota: () => j("/api/配额"),
  quotaBar: (arm) => j(`/api/配额条${arm ? `?arm=${encodeURIComponent(arm)}` : ""}`),
  occupancies: () => j("/api/占用明细"),
  createOccupancy: (body) => j("/api/占用明细", { method: "POST", body: JSON.stringify(body) }),
  supplementOccupancy: (id, body) =>
    j(`/api/占用明细/${id}/补占用`, { method: "POST", body: JSON.stringify(body) }),
  overageProjection: (arm) =>
    j(`/api/超额投影${arm ? `?arm=${encodeURIComponent(arm)}` : ""}`),
  manualOverage: (body) =>
    j("/api/超额投影/手改", { method: "POST", body: JSON.stringify(body) }),
  replayOverage: (body) =>
    j("/api/超额投影/重放", { method: "POST", body: JSON.stringify(body || {}) }),
  diffStele: () => j("/api/差额碑?limit=8"),
  setOverageTruth: (truthSource) =>
    j("/api/超额真源", { method: "POST", body: JSON.stringify({ truth_source: truthSource }) }),
  policy: () => j("/api/重启策"),
  setPolicy: (body) => j("/api/重启策", { method: "POST", body: JSON.stringify(body) }),
  align: (arm) => j(`/api/对读${arm ? `?arm=${encodeURIComponent(arm)}` : ""}`),
  settings: () => j("/api/舱规"),
  events: () => j("/api/事件"),
};
