const fmt = (n) => Math.round(Number(n ?? 0) * 100) / 100;

export default function QuotaAlignBadge({ alignment }) {
  if (!alignment) return null;
  const ok = Boolean(alignment["配额齐"]);
  const ev = alignment["证据"] || {};
  const water = ev["配额水位"] || {};
  const summary = ev["明细汇总"] || {};
  const gaps = alignment["缺口"] || [];
  const rolledBack = alignment["已退回"] || [];
  return (
    <div className="panel" data-testid="quota-align">
      <h2>配额对齐</h2>
      <p>
        <span className={`tag ${ok ? "ok" : "bad"}`}>配额齐 · {alignment["灯"] || (ok ? "绿" : "红")}</span>
        <span className="source-badge">{alignment["真源"]}</span>
      </p>
      {gaps.length > 0 && (
        <ul data-testid="quota-align-gaps">
          {gaps.map((g, i) => (
            <li key={i}>{g}</li>
          ))}
        </ul>
      )}
      {rolledBack.length > 0 && <p>本次读取已同命运退回：{rolledBack.join("、")}</p>}
      <p>
        投影 {ev["投影家数"]} 家 · 明细重放 {ev["重放家数"]} 家 · 配额水位 {fmt(water.cpu_used)}c/
        {water.mem_used_mb}MB · 明细汇总 {fmt(summary.cpu_used)}c/{summary.mem_used_mb}MB
      </p>
    </div>
  );
}
