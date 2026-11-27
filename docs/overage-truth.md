# 超额家数投影真源

本改动只处理“超额家数”的投影卡与配额条占用明细一致性，不改探针缺口桶，也不改顶格时是否允许启动。

## 选定真源

产品默认臂为 **以配额条占用明细重放为准**：

- `quota_occupancies` 是占用明细；
- 超额家数由 `cpu_used > cpu_entitlement OR mem_used_mb > mem_entitlement_mb` 的明细行数重放得到；
- `overage_projection.overage_count` 是缓存/物化卡，读侧发现偏差会在同库事务内纠正；
- `overage_diff_stele` 是差额碑，记录手改、重放、占用写入前后的卡数、明细数、差额和残余差额。

另一臂 **以对读屏物化投影卡为准** 也保留为可显式选择的验证臂：

- 页面权威家数跟 `overage_projection.overage_count`；
- 占用明细只作附件和重放参考；
- 重放只写差额碑，不覆盖手改后的投影卡。

两臂可分别通过 `truth_source=detail|card`、中文 `真源=跟明细|跟卡`，或设置项 `overage_truth_source` 验证。环境变量支持 `OVERAGE_TRUTH_SOURCE` / `OVERAGE_TRUTH_ARM`。

## 关键接口

- `GET /api/对读?arm=detail|card`：对读屏投影读侧。
- `GET /api/配额条?arm=detail|card`：配额、占用明细和超额投影。
- `GET /api/占用明细`：占用明细。
- `POST /api/占用明细`：写占用，并在同一事务推进家数。
- `POST /api/占用明细/{id}/补占用`：补占用并原子纠偏。
- `POST /api/超额投影/手改`：手改投影卡，支持 `expected_version` 乐观锁。
- `POST /api/超额投影/重放`：按选定臂重放/对账。
- `GET /api/差额碑`：差额碑记录。
- `POST /api/超额真源`：切换当前选定臂。

## 夹具与核验

```bash
PYTHONPATH=backend python3 -m unittest discover -s backend/tests -p 'test_*.py'
python3 scripts/verify_overage_truth.py
```

夹具覆盖：

1. 手改投影卡为三、占用明细为二，再重放：分别验证跟卡保留三、跟明细纠正为二。
2. 占用已齐、投影为零：明细臂读时纠偏；补占用与家数推进同事务。
3. 并发手改投影：`version` 比较交换保证只有一个赢家，过期版本返回冲突。
4. 半截单家/双家写入失败：占用、投影推进、差额碑随同一事务回滚。
