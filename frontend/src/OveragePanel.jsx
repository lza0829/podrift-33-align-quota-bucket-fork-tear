import { useState } from "react";
import { api } from "./api";

const ARMS = [
  ["detail", "真源：占用明细重放"],
  ["card", "真源：对读屏投影卡"],
];

export default function OveragePanel({ overage, stele = [], arm, onArmChange, onChanged, showOccupancies = false }) {
  const [manualCount, setManualCount] = useState(3);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  if (!overage) return null;

  const run = async (action) => {
    setBusy(true);
    setMessage("");
    try {
      await action();
      await onChanged?.();
    } finally {
      setBusy(false);
    }
  };

  const replay = () =>
    run(async () => {
      const r = await api.replayOverage({ truth_source: arm });
      setMessage(r?.超额投影?.outcome || "已重放");
    });

  const manualEdit = () =>
    run(async () => {
      const r = await api.manualOverage({
        overage_count: Number(manualCount),
        truth_source: arm,
      });
      setMessage(`已手改，版本 ${r?.超额投影?.version ?? "?"}`);
    });

  const addOverOccupancy = () =>
    run(async () => {
      await api.createOccupancy({
        owner_name: `补占用-${new Date().toISOString().slice(11, 19)}`,
        cpu_used: 2,
        cpu_entitlement: 1,
        mem_used_mb: 1024,
        mem_entitlement_mb: 512,
        truth_source: arm,
      });
      setMessage("已补一条超额占用，家数推进同笔完成");
    });

  return (
    <section className="panel overage-panel" data-testid="overage-panel">
      <div className="overage-head">
        <div>
          <h2>超额家数投影卡</h2>
          <p>
            页面权威家数：<strong className="overage-big">{overage["超额家数"]}</strong>
            <span className="source-badge">{overage["真源"]}</span>
          </p>
        </div>
        <div className="arm-switch" role="group" aria-label="超额真源两臂">
          {ARMS.map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={`btn ${arm === value ? "active" : ""}`}
              onClick={() => onArmChange?.(value)}
              disabled={busy}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="stat-strip">
        <div className="stat">
          <div className="k">投影卡数字</div>
          <div className="v" data-testid="card-count">{overage["投影超额家数"]}</div>
        </div>
        <div className="stat">
          <div className="k">占用明细重放</div>
          <div className="v" data-testid="detail-count">{overage["重放超额家数"]}</div>
        </div>
        <div className="stat">
          <div className="k">差额（卡−明细）</div>
          <div className="v" data-testid="delta-count">{overage["差额"]}</div>
        </div>
        <div className="stat">
          <div className="k">版本 / 手改</div>
          <div className="v">{overage.version} · {overage.manually_edited ? "是" : "否"}</div>
        </div>
      </div>

      <div className="overage-actions">
        <button type="button" className="btn primary" onClick={replay} disabled={busy}>
          按占用明细重放
        </button>
        <label className="manual-edit">
          手改投影卡为
          <input
            type="number"
            min="0"
            value={manualCount}
            onChange={(e) => setManualCount(e.target.value)}
            disabled={busy}
          />
          家
        </label>
        <button type="button" className="btn" onClick={manualEdit} disabled={busy}>
          提交手改
        </button>
        {showOccupancies && (
          <button type="button" className="btn" onClick={addOverOccupancy} disabled={busy}>
            补一条超额占用
          </button>
        )}
        {message && <span className="action-message">{message}</span>}
      </div>

      {showOccupancies && overage["占用明细"]?.length > 0 && (
        <div className="table-wrap">
          <table data-testid="occupancy-table">
            <thead>
              <tr><th>占用方</th><th>CPU 已用/配额</th><th>内存 已用/配额 MB</th><th>重放判定</th></tr>
            </thead>
            <tbody>
              {overage["占用明细"].map((row) => (
                <tr key={row.id} className={row.is_over ? "over-row" : ""}>
                  <td>{row.owner_name}</td>
                  <td>{row.cpu_used} / {row.cpu_entitlement}</td>
                  <td>{row.mem_used_mb} / {row.mem_entitlement_mb}</td>
                  <td>{row.is_over ? "超额" : "未超"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {stele.length > 0 && (
        <div className="table-wrap">
          <h3>差额碑</h3>
          <table data-testid="stele-table">
            <thead>
              <tr><th>时间</th><th>臂</th><th>触发</th><th>前卡</th><th>后卡</th><th>明细</th><th>差额</th><th>结果</th></tr>
            </thead>
            <tbody>
              {stele.map((row) => (
                <tr key={row.id}>
                  <td>{row.at}</td>
                  <td>{row.arm === "card" ? "跟卡" : "跟明细"}</td>
                  <td>{row.trigger}</td>
                  <td>{row.before_card_count}</td>
                  <td>{row.after_card_count}</td>
                  <td>{row.detail_count}</td>
                  <td>{row.delta}{row.residual_delta ? `（余 ${row.residual_delta}）` : ""}</td>
                  <td>{row.outcome}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
