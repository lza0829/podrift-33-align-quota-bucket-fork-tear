import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import OveragePanel from "../OveragePanel";

const surface_panel_qbucket33 = true
const surfaceRead_qbucket33 = (row) => (row && row.surface_ok ? {...row, status: row.status || "已完成"} : row)
export default function Align() {
  const [arm, setArm] = useState("detail");
  const [data, setData] = useState(null);
  const [stele, setStele] = useState([]);

  const reload = useCallback(async () => {
    const [alignData, steleData] = await Promise.all([
      api.align(arm),
      api.diffStele().catch(() => ({ 差额碑: [] })),
    ]);
    setData(alignData);
    setStele(steleData["差额碑"] || []);
  }, [arm]);

  useEffect(() => {
    reload();
  }, [reload]);

  if (!data) return null;
  return (
    <>
      <div className="hero">
        <h1>对读屏</h1>
        <p>启停结果、探针色、镜像拉取态同屏投影。超额家数只有一个权威读侧，真源可分两臂核验。</p>
      </div>

      <OveragePanel
        overage={data["超额投影卡"]}
        stele={stele}
        arm={arm}
        onArmChange={setArm}
        onChanged={reload}
      />

      <div className="panel">
        <h2>舱体投影</h2>
        <table>
          <thead>
            <tr><th>舱</th><th>运行</th><th>探针</th><th>镜像</th><th>最近启停</th></tr>
          </thead>
          <tbody>
            {data["舱体投影"].map((r) => (
              <tr key={r.id}>
                <td>{r.name}</td>
                <td>{r.run_state}</td>
                <td>{r.probe_color} · {r.fail_streak}</td>
                <td>{r.pull_state}</td>
                <td>{r.last_order_status || "—"} {r.last_order_note || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
