"""配额对齐收口夹具：齐绿宣称必须能由 占用明细 ∪ 超额投影 ∪ 事件旁读 同命运重放。

覆盖任务复现：
1. 投影绿明细顶格（配额条水位被偷刷顶格、投影卡被摘）→ 同事务退回；
2. 明细低水位投影记超额 → 跟明细臂读时纠偏；
3. 旁读改写后投影被偷改 → 旁读事件与差额碑可重放齐绿宣称；
4. 手改明细与刷投影交错 → 版本锁与同命运写入收束，不得半截拧花。
"""
from __future__ import annotations

import importlib.util
import unittest

from tests import fixtures_overage as fixtures
from app.db import db
from app.services import overage as svc
from app.services import quota_align as qa

_HAS_HTTP = importlib.util.find_spec("fastapi") is not None and importlib.util.find_spec("httpx") is not None


def reset_all() -> None:
    fixtures.reset_overage_tables()
    with db() as conn:
        conn.execute("UPDATE quotas SET cpu_used = 0, mem_used_mb = 0 WHERE id = 1")
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM settings WHERE key = ?", (qa.LAST_VERDICT_KEY,))


def tamper_peg_bar_and_delete_projection(conn) -> None:
    """模拟旧假绿刷法：配额条水位顶格 + 投影卡被摘。"""
    conn.execute("UPDATE quotas SET cpu_used = cpu_limit, mem_used_mb = mem_limit_mb WHERE id = 1")
    conn.execute("DELETE FROM overage_projection")


def quota_row(conn) -> dict:
    return dict(conn.execute("SELECT * FROM quotas WHERE id = 1").fetchone())


def align_events(conn) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM events WHERE kind = ? ORDER BY id", (qa.ALIGN_EVENT_KIND,)
        ).fetchall()
    ]


class QuotaAlignClosureTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_all()

    def test_pegged_bar_and_deleted_projection_rolled_back_same_fate(self) -> None:
        """复现一：投影绿明细顶格。水位顶格 + 投影卡被摘后，一次读取同事务退回两侧。"""
        with db() as conn:
            fixtures.insert_over_detail(conn, owner_name="超额户", cpu_used=2.0, mem_used_mb=1024)
            fixtures.insert_over_detail(
                conn, owner_name="正常户", cpu_used=0.5, cpu_entitlement=0.5,
                mem_used_mb=256, mem_entitlement_mb=256,
            )
            conn.execute(
                "UPDATE quota_occupancies SET is_over = 0 WHERE owner_name = '正常户'"
            )
            conn.execute("UPDATE quotas SET cpu_used = 2.5, mem_used_mb = 1280 WHERE id = 1")
            tamper_peg_bar_and_delete_projection(conn)

        with db() as conn:
            verdict = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL, trigger="测试")

        self.assertTrue(verdict["配额齐"])
        self.assertEqual(verdict["灯"], "绿")
        self.assertEqual(verdict["outcome"], "realigned")
        self.assertEqual(sorted(verdict["已退回"]), ["投影卡", "配额水位"])
        self.assertEqual(verdict["证据"]["投影家数"], 1)
        self.assertEqual(verdict["证据"]["重放家数"], 1)
        self.assertEqual(verdict["证据"]["配额水位"]["cpu_used"], 2.5)
        self.assertEqual(verdict["证据"]["配额水位"]["mem_used_mb"], 1280)

        with db() as conn:
            # 证据落库：配额条水位退回明细汇总，投影卡重建为重放家数。
            quota = quota_row(conn)
            self.assertEqual((quota["cpu_used"], quota["mem_used_mb"]), (2.5, 1280))
            card = conn.execute(
                "SELECT overage_count FROM overage_projection WHERE id = 1"
            ).fetchone()
            self.assertEqual(card["overage_count"], 1)
            # 审计：投影退回与水位退回都有差额碑。
            triggers = [
                r["trigger"]
                for r in conn.execute("SELECT trigger FROM overage_diff_stele").fetchall()
            ]
            self.assertIn("read_repair", triggers)
            self.assertIn("quota_align_replay", triggers)
            # 旁读：齐绿宣称可由事件重放。
            events = align_events(conn)
            self.assertTrue(events)
            self.assertIn("配额齐=绿", events[-1]["detail"])

        with db() as conn:
            again = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL)
        self.assertTrue(again["配额齐"])
        self.assertEqual(again["outcome"], "aligned")
        self.assertEqual(again["已退回"], [])

    def test_projection_excess_over_low_details_realigned_on_read(self) -> None:
        """复现二：明细低水位、投影记超额。跟明细臂读时把刷投影退回。"""
        with db() as conn:
            fixtures.insert_over_detail(conn, owner_name="唯一超额户")
            svc.manually_set_card(conn, 3, expected_version=1, note="刷投影为三")

        with db() as conn:
            verdict = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL)

        self.assertTrue(verdict["配额齐"])
        self.assertEqual(verdict["证据"]["投影家数"], 1)
        self.assertEqual(verdict["证据"]["重放家数"], 1)
        self.assertIn("投影卡", verdict["已退回"])

        with db() as conn:
            card = conn.execute(
                "SELECT overage_count FROM overage_projection WHERE id = 1"
            ).fetchone()
            self.assertEqual(card["overage_count"], 1)

    def test_side_read_and_audit_replay_the_green_claim(self) -> None:
        """复现三：旁读改写后投影被偷改。纠偏后旁读事件与差额碑共同钉住齐绿。"""
        with db() as conn:
            fixtures.insert_over_detail(
                conn, owner_name="旁读户甲", cpu_used=1.0, cpu_entitlement=0.5
            )
            fixtures.insert_over_detail(
                conn, owner_name="旁读户乙", cpu_used=1.0, cpu_entitlement=0.5
            )
            conn.execute("UPDATE quotas SET cpu_used = 2.0, mem_used_mb = 2048 WHERE id = 1")
            tamper_peg_bar_and_delete_projection(conn)

        with db() as conn:
            first = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL, trigger="对读屏")
        self.assertTrue(first["配额齐"])
        self.assertIsNotNone(first["证据"]["旁读事件_id"])
        self.assertEqual(len(first["证据"]["差额碑_ids"]), 2)

        with db() as conn:
            events = align_events(conn)
            self.assertEqual(len(events), 1)
            self.assertIn("对读屏", events[0]["detail"])
            stele_outcomes = [
                r["outcome"]
                for r in conn.execute("SELECT outcome FROM overage_diff_stele").fetchall()
            ]
            self.assertIn("realigned_to_detail", stele_outcomes)
            self.assertIn("quota_bar_realigned_to_detail", stele_outcomes)

        with db() as conn:
            # 齐绿不得与配额证据各说各话：重放一致，无需再退回，也不再刷旁读。
            second = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL)
            self.assertTrue(second["配额齐"])
            self.assertEqual(second["已退回"], [])
            self.assertEqual(len(align_events(conn)), 1)

    def test_repair_false_read_is_pure_side_read_naming_gaps(self) -> None:
        """纯旁读（repair=False）不写库，只把缺口摆出来。"""
        with db() as conn:
            fixtures.insert_over_detail(conn, owner_name="旁读缺口户")
            tamper_peg_bar_and_delete_projection(conn)

        with db() as conn:
            verdict = qa.evaluate_quota_alignment(
                conn, svc.TRUTH_DETAIL, repair=False, record=False
            )

        self.assertFalse(verdict["配额齐"])
        self.assertEqual(verdict["灯"], "红")
        self.assertEqual(verdict["outcome"], "gap_open")
        self.assertIn("配额条水位与占用明细汇总分叉", verdict["缺口"])
        self.assertIn("超额投影卡与占用明细重放差额未收束", verdict["缺口"])

        with db() as conn:
            quota = quota_row(conn)
            self.assertEqual((quota["cpu_used"], quota["mem_used_mb"]), (4.0, 2048))
            self.assertEqual(align_events(conn), [])
            self.assertEqual(
                conn.execute("SELECT COUNT(*) AS c FROM overage_diff_stele").fetchone()["c"], 0
            )

    def test_card_arm_gap_freezes_green_but_keeps_manual_card(self) -> None:
        """跟卡臂保留手改卡权威，但残余差额未收束时配额齐不得亮绿。"""
        with db() as conn:
            fixtures.projection_three_details_two(conn)
            svc.sync_quota_bar_from_details(conn)

        with db() as conn:
            verdict = qa.evaluate_quota_alignment(conn, svc.TRUTH_CARD)

        self.assertFalse(verdict["配额齐"])
        self.assertEqual(verdict["缺口"], ["超额投影卡与占用明细重放差额未收束"])
        self.assertEqual(verdict["证据"]["投影家数"], 3)
        self.assertEqual(verdict["证据"]["重放家数"], 2)

        with db() as conn:
            card = conn.execute(
                "SELECT overage_count FROM overage_projection WHERE id = 1"
            ).fetchone()
            self.assertEqual(card["overage_count"], 3)
            gap_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM overage_diff_stele WHERE trigger = 'quota_align_gap'"
                ).fetchall()
            ]
            self.assertEqual(len(gap_rows), 1)
            self.assertEqual(gap_rows[0]["outcome"], "gap_open")
            self.assertEqual(gap_rows[0]["residual_delta"], 1)

        with db() as conn:
            # 缺口未收束：持续红灯，但不重复钉缺口碑。
            again = qa.evaluate_quota_alignment(conn, svc.TRUTH_CARD)
            self.assertFalse(again["配额齐"])
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM overage_diff_stele WHERE trigger = 'quota_align_gap'"
                ).fetchone()["c"],
                1,
            )

    def test_manual_edit_interleaved_with_occupancy_writes_converges(self) -> None:
        """复现四：手改投影与明细写入交错。同命运写入后齐绿与证据一致。"""
        with db() as conn:
            svc.manually_set_card(conn, 5, expected_version=1, note="手改投影五")
            svc.add_occupancy(
                conn, owner_name="交错户甲", cpu_used=2, cpu_entitlement=1,
                truth_source=svc.TRUTH_DETAIL,
            )
            svc.add_occupancy(
                conn, owner_name="交错户乙", mem_used_mb=1024, mem_entitlement_mb=512,
                truth_source=svc.TRUTH_DETAIL,
            )

        with db() as conn:
            verdict = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL)

        self.assertTrue(verdict["配额齐"])
        self.assertEqual(verdict["证据"]["投影家数"], 2)
        self.assertEqual(verdict["证据"]["重放家数"], 2)
        self.assertEqual(verdict["证据"]["配额水位"]["cpu_used"], 2.0)
        self.assertEqual(verdict["证据"]["配额水位"]["mem_used_mb"], 1024)

        with db() as conn:
            quota = quota_row(conn)
            usage = svc.replay_quota_usage(conn)
            self.assertEqual(quota["cpu_used"], usage["cpu_used"])
            self.assertEqual(quota["mem_used_mb"], usage["mem_used_mb"])

    def test_occupancy_writes_sync_quota_bar_same_fate(self) -> None:
        """占用写入与配额条水位同笔事务推进；半截失败整笔回滚。"""
        with db() as conn:
            svc.add_occupancy(
                conn, owner_name="同步户", cpu_used=1.5, mem_used_mb=512,
                cpu_entitlement=1.0, mem_entitlement_mb=512,
                truth_source=svc.TRUTH_DETAIL,
            )
            quota = quota_row(conn)
            self.assertEqual((quota["cpu_used"], quota["mem_used_mb"]), (1.5, 512))

        with self.assertRaises(RuntimeError):
            with db() as conn:
                svc.add_occupancy(
                    conn, owner_name="半截水位户", cpu_used=3, cpu_entitlement=1,
                    truth_source=svc.TRUTH_DETAIL, fail_after_write=True,
                )

        with db() as conn:
            quota = quota_row(conn)
            self.assertEqual((quota["cpu_used"], quota["mem_used_mb"]), (1.5, 512))
            verdict = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL)
            self.assertTrue(verdict["配额齐"])
            self.assertEqual(verdict["已退回"], [])


@unittest.skipUnless(_HAS_HTTP, "fastapi/httpx not available")
class QuotaAlignApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        cls.client = TestClient(app)

    def setUp(self) -> None:
        reset_all()

    def test_align_and_quota_bar_surfaces_agree_on_verdict(self) -> None:
        with db() as conn:
            fixtures.insert_over_detail(conn, owner_name="双屏户")
            svc.sync_quota_bar_from_details(conn)

        align = self.client.get("/api/对读?arm=detail").json()
        bar = self.client.get("/api/配额条?arm=detail").json()

        self.assertIn("配额对齐", align)
        self.assertIn("配额对齐", bar)
        self.assertTrue(align["配额齐"])
        self.assertTrue(bar["配额齐"])
        self.assertEqual(
            align["配额对齐"]["证据"]["投影家数"], bar["配额对齐"]["证据"]["投影家数"]
        )
        self.assertEqual(
            align["配额对齐"]["证据"]["重放家数"], bar["配额对齐"]["证据"]["重放家数"]
        )
        self.assertEqual(bar["配额"]["cpu_used"], bar["配额对齐"]["证据"]["明细汇总"]["cpu_used"])
        self.assertEqual(
            bar["配额"]["mem_used_mb"], bar["配额对齐"]["证据"]["明细汇总"]["mem_used_mb"]
        )

    def test_align_surface_rolls_back_tamper_in_one_read(self) -> None:
        with db() as conn:
            fixtures.insert_over_detail(conn, owner_name="对读退回户")
            tamper_peg_bar_and_delete_projection(conn)

        align = self.client.get("/api/对读").json()
        self.assertTrue(align["配额齐"])
        self.assertEqual(sorted(align["配额对齐"]["已退回"]), ["投影卡", "配额水位"])
        self.assertEqual(align["配额"]["cpu_used"], 2.0)

        events = self.client.get("/api/事件").json()
        self.assertTrue(any(e["kind"] == "配额对齐" for e in events))

    def test_order_flow_reports_truth_and_keeps_evidence(self) -> None:
        """启停单：失败不得被刷成成功；成功不得偷改配额证据。"""
        with db() as conn:
            conn.execute("DELETE FROM start_orders")
            conn.execute("UPDATE pods SET run_state = '已停止'")

        ok = self.client.post("/api/启停单", json={"pod_id": 1, "action": "启动"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["status"], "已完成")

        with db() as conn:
            quota = quota_row(conn)
            usage = svc.replay_quota_usage(conn)
            self.assertEqual(quota["cpu_used"], usage["cpu_used"])
            self.assertEqual(quota["mem_used_mb"], usage["mem_used_mb"])
            # 投影卡仍在（不再被摘），家数与明细重放一致。
            card = conn.execute("SELECT overage_count FROM overage_projection WHERE id=1").fetchone()
            self.assertIsNotNone(card)
            self.assertEqual(card["overage_count"], svc.replay_detail_count(conn))

        align = self.client.get("/api/对读").json()
        self.assertTrue(align["配额齐"])

        # 镜像未就绪 → 整笔失败，且不得被回执刷成成功。
        bad = self.client.post("/api/启停单", json={"pod_id": 2, "action": "启动"})
        self.assertEqual(bad.status_code, 200)
        self.assertEqual(bad.json()["status"], "失败")
        self.assertEqual(bad.json()["note"], "镜像未就绪")
        self.assertNotIn("surface_ok", bad.json())

        with db() as conn:
            quota_after = quota_row(conn)
            self.assertEqual(quota_after["cpu_used"], usage["cpu_used"])
            self.assertEqual(quota_after["mem_used_mb"], usage["mem_used_mb"])


if __name__ == "__main__":
    unittest.main()
