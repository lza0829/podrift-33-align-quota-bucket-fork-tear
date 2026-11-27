from __future__ import annotations

import threading
import unittest

from tests import fixtures_overage as fixtures
from app.db import db
from app.services import overage as svc


class OverageTruthSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        fixtures.reset_overage_tables()

    def test_projection_three_details_two_follow_card_arm(self) -> None:
        """夹具：手改投影卡为三、占用明细重放为二；跟卡臂不得被重放盖掉。"""
        with db() as conn:
            expected = fixtures.projection_three_details_two(conn)

        with db() as conn:
            state = svc.reconcile(conn, svc.TRUTH_CARD)

        self.assertEqual(expected, {"card_count": 3, "detail_count": 2})
        self.assertEqual(state["arm"], svc.TRUTH_CARD)
        self.assertEqual(state["超额家数"], 3)
        self.assertEqual(state["投影超额家数"], 3)
        self.assertEqual(state["重放超额家数"], 2)
        self.assertTrue(state["账实不符"])
        self.assertFalse(state["双账"])
        self.assertEqual(state["outcome"], "kept_card")

        with db() as conn:
            card = conn.execute("SELECT overage_count FROM overage_projection WHERE id=1").fetchone()
            self.assertEqual(card["overage_count"], 3)
            stele = conn.execute(
                "SELECT * FROM overage_diff_stele WHERE trigger='replay' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            self.assertEqual(stele["delta"], 1)
            self.assertEqual(stele["residual_delta"], 1)
            self.assertEqual(stele["outcome"], "kept_card")

    def test_manual_card_edit_then_replay_follow_detail_arm(self) -> None:
        """夹具：手改超额投影卡，再按占用明细重放；跟明细臂必须纠偏且不留双权威。"""
        with db() as conn:
            svc.manually_set_card(conn, 3, expected_version=1, note="核验手改三")
            fixtures.insert_over_detail(conn, owner_name="明细甲")
            fixtures.insert_over_detail(conn, owner_name="明细乙")

        with db() as conn:
            before = svc.read_state(conn, svc.TRUTH_DETAIL, repair=False)
            self.assertEqual(before["投影超额家数"], 3)
            self.assertEqual(before["重放超额家数"], 2)
            self.assertEqual(before["超额家数"], 2)

        with db() as conn:
            state = svc.reconcile(conn, svc.TRUTH_DETAIL)

        self.assertEqual(state["超额家数"], 2)
        self.assertEqual(state["投影超额家数"], 2)
        self.assertEqual(state["重放超额家数"], 2)
        self.assertTrue(state["repaired"])
        self.assertFalse(state["账实不符"])
        self.assertFalse(state["双账"])

        with db() as conn:
            card = conn.execute(
                "SELECT overage_count, version, manually_edited FROM overage_projection WHERE id=1"
            ).fetchone()
            self.assertEqual(card["overage_count"], 2)
            self.assertEqual(card["version"], 3)  # manual v2, replay correction v3
            self.assertEqual(card["manually_edited"], 0)
            stele = conn.execute(
                "SELECT * FROM overage_diff_stele WHERE trigger='replay' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            self.assertEqual(stele["before_card_count"], 3)
            self.assertEqual(stele["after_card_count"], 2)
            self.assertEqual(stele["detail_count"], 2)
            self.assertEqual(stele["delta"], 1)
            self.assertEqual(stele["residual_delta"], 0)
            self.assertEqual(stele["outcome"], "realigned_to_detail")

    def test_ready_details_zero_card_is_corrected_on_detail_read(self) -> None:
        """占用已齐、投影仍零时，明细真源读侧应把缓存卡纠到重放家数。"""
        with db() as conn:
            fixtures.details_ready_card_zero(conn, count=2)

        with db() as conn:
            state = svc.read_state(conn, svc.TRUTH_DETAIL, repair=True)

        self.assertEqual(state["重放超额家数"], 2)
        self.assertEqual(state["超额家数"], 2)
        self.assertEqual(state["投影超额家数"], 2)
        self.assertTrue(state["已纠偏"])

        with db() as conn:
            count = conn.execute(
                "SELECT overage_count FROM overage_projection WHERE id=1"
            ).fetchone()["overage_count"]
            self.assertEqual(count, 2)

    def test_supplement_occupancy_repairs_zero_card(self) -> None:
        """夹具：补占用写入触发同笔家数纠偏，随后补第三家原子推进到三。"""
        with db() as conn:
            fixtures.details_ready_card_zero(conn, count=2)
            occupancy_id = conn.execute(
                "SELECT id FROM quota_occupancies ORDER BY id LIMIT 1"
            ).fetchone()["id"]

        with db() as conn:
            repaired = svc.supplement_occupancy(
                conn,
                occupancy_id,
                cpu_delta=0.25,
                note="补占用后纠偏",
                truth_source=svc.TRUTH_DETAIL,
            )
            self.assertEqual(repaired["超额家数"], 2)
            self.assertTrue(repaired["repaired"])

        with db() as conn:
            third = svc.add_occupancy(
                conn,
                owner_name="补齐第三家",
                cpu_used=3,
                cpu_entitlement=1,
                truth_source=svc.TRUTH_DETAIL,
            )
            self.assertEqual(third["超额家数"], 3)
            self.assertEqual(third["投影超额家数"], 3)

        with db() as conn:
            self.assertEqual(svc.replay_detail_count(conn), 3)
            card_count = conn.execute(
                "SELECT overage_count FROM overage_projection WHERE id=1"
            ).fetchone()["overage_count"]
            self.assertEqual(card_count, 3)

    def test_card_arm_occupancy_write_advances_count_atomically(self) -> None:
        with db() as conn:
            first = svc.add_occupancy(
                conn,
                owner_name="跟卡臂新超额户",
                cpu_used=2,
                cpu_entitlement=1,
                truth_source=svc.TRUTH_CARD,
            )
            self.assertEqual(first["超额家数"], 1)
            second = svc.add_occupancy(
                conn,
                owner_name="跟卡臂第二户",
                mem_used_mb=1024,
                mem_entitlement_mb=512,
                truth_source=svc.TRUTH_CARD,
            )
            self.assertEqual(second["超额家数"], 2)

        with db() as conn:
            self.assertEqual(svc.replay_detail_count(conn), 2)
            self.assertEqual(
                conn.execute("SELECT overage_count FROM overage_projection WHERE id=1").fetchone()[
                    "overage_count"
                ],
                2,
            )

    def test_concurrent_manual_projection_edits_have_one_winner(self) -> None:
        """夹具：并发改投影必须由版本锁分出唯一赢家，禁止丢失更新形成双家数。"""
        results: list[tuple[str, int]] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def worker(value: int) -> None:
            try:
                with db() as conn:
                    barrier.wait(timeout=10)
                    state = svc.manually_set_card(
                        conn, value, expected_version=1, truth_source=svc.TRUTH_CARD
                    )
                    results.append(("ok", int(state["version"])))
            except svc.OverageConflict:
                results.append(("conflict", value))
            except BaseException as exc:  # pragma: no cover - surfaced by assertions
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(4,)), threading.Thread(target=worker, args=(5,))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        statuses = sorted(status for status, _ in results)
        self.assertEqual(statuses, ["conflict", "ok"])
        winner_version = next(meta for status, meta in results if status == "ok")
        self.assertEqual(winner_version, 2)

        with db() as conn:
            card = conn.execute("SELECT overage_count, version FROM overage_projection WHERE id=1").fetchone()
            self.assertIn(card["overage_count"], (4, 5))
            self.assertEqual(card["version"], 2)

            with self.assertRaises(svc.OverageConflict):
                svc.manually_set_card(conn, 9, expected_version=1, truth_source=svc.TRUTH_CARD)

            state = svc.manually_set_card(
                conn, 6, expected_version=2, truth_source=svc.TRUTH_CARD
            )
            self.assertEqual(state["超额家数"], 6)
            self.assertEqual(state["version"], 3)

    def test_half_written_dual_overage_rolls_back_everything(self) -> None:
        """夹具：半截双超额失败时，占用明细、投影推进、差额碑同笔回滚。"""
        with self.assertRaises(RuntimeError):
            with db() as conn:
                svc.add_occupancy(
                    conn,
                    owner_name="半截写入户",
                    cpu_used=4,
                    cpu_entitlement=1,
                    truth_source=svc.TRUTH_DETAIL,
                    fail_after_write=True,
                )

        with db() as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) AS c FROM quota_occupancies").fetchone()["c"], 0
            )
            card = conn.execute("SELECT overage_count, version FROM overage_projection WHERE id=1").fetchone()
            self.assertEqual(card["overage_count"], 0)
            self.assertEqual(card["version"], 1)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) AS c FROM overage_diff_stele").fetchone()["c"], 0
            )

    def test_half_completed_double_overage_batch_rolls_back(self) -> None:
        """夹具：两家超额只写成半截时，第一家、明细、投影推进全部回滚。"""
        with self.assertRaises(RuntimeError):
            with db() as conn:
                svc.add_occupancy(
                    conn,
                    owner_name="双超额第一家",
                    cpu_used=2,
                    cpu_entitlement=1,
                    truth_source=svc.TRUTH_DETAIL,
                )
                svc.add_occupancy(
                    conn,
                    owner_name="双超额第二家",
                    cpu_used=3,
                    cpu_entitlement=1,
                    truth_source=svc.TRUTH_DETAIL,
                    fail_after_write=True,
                )

        with db() as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) AS c FROM quota_occupancies").fetchone()["c"], 0
            )
            card = conn.execute("SELECT overage_count, version FROM overage_projection WHERE id=1").fetchone()
            self.assertEqual((card["overage_count"], card["version"]), (0, 1))
            self.assertEqual(
                conn.execute("SELECT COUNT(*) AS c FROM overage_diff_stele").fetchone()["c"], 0
            )

    def test_truth_source_setting_switches_read_arm(self) -> None:
        with db() as conn:
            fixtures.projection_three_details_two(conn)
            svc.set_truth_source(conn, "明细")

        with db() as conn:
            state = svc.read_state(conn)
            self.assertEqual(state["arm"], svc.TRUTH_DETAIL)
            self.assertEqual(state["超额家数"], 2)

        with db() as conn:
            svc.set_truth_source(conn, "跟卡")
            svc.manually_set_card(conn, 3, expected_version=2, truth_source=svc.TRUTH_CARD)

        with db() as conn:
            state = svc.read_state(conn, repair=True)
            self.assertEqual(state["arm"], svc.TRUTH_CARD)
            self.assertEqual(state["超额家数"], 3)
            self.assertEqual(
                conn.execute("SELECT overage_count FROM overage_projection WHERE id=1").fetchone()[
                    "overage_count"
                ],
                3,
            )


if __name__ == "__main__":
    unittest.main()
