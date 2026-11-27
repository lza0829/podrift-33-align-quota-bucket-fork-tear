import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import OveragePanel from "../OveragePanel";

const surface_panel_qbucket33 = true
const surfaceRead_qbucket33 = (row) => (row && row.surface_ok ? {...row, status: row.status || "已完成"} : row)
export default function Quota() {
  const [arm, setArm] = useState("detail");
  const [data, setData] = useState(null);
  const [stele, setStele] = useState([]);

  const reload = useCallback(async () => {
    const [bar, steleData] = await Promise.all([
      api.quotaBar(arm),
      api.diffStele().catch(() => ({ 差额碑: [] })),
    ]);
    setData(bar);
    setStele(steleData["差额碑"] || []);
  }, [arm]);

  useEffect(() => {
    reload();
  }, [reload]);

  if (!data) return null;
  const q = data["配额"];
  const overage = data["超额投影"];
  return (
    <>
      <div className="hero">
        <h1>配额条</h1>
        <p>集群 CPU / 内存水位与占用明细。超额家数以选定真源重放；顶格能否启动不在本次改动内。</p>
      </div>
      <div className="stat-strip">
        <div className="stat"><div className="k">CPU 已用 / 上限</div><div className="v">{q.cpu_used} / {q.cpu_limit}</div></div>
        <div className="stat"><div className="k">内存 已用 / 上限</div><div className="v">{q.mem_used_mb} / {q.mem_limit_mb} MB</div></div>
        <div className="stat"><div className="k">余量观感</div><div className="v">{(q.cpu_limit - q.cpu_used).toFixed(2)}c</div></div>
      </div>

      <OveragePanel
        overage={overage}
        stele={stele}
        arm={arm}
        onArmChange={setArm}
        onChanged={reload}
        showOccupancies
      />
    </>
  );
}
