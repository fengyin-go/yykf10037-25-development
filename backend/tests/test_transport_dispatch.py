"""交通调度·时段用车联领域测试。

覆盖题述调度全流程：
- 按人数与出动/返程时段筛选，车辆认到车牌与实际可坐人数；
- 甲乙两队时段有 10 分钟交集时不能都动用最后一辆中巴，冲突要精确到时段；
- 断线恢复带回已取得的用车资格；
- 队伍取消后持作废联不能要回已让给别队的时段；
- 失资格班组从确认结果返回筛选页，保留起止时刻条件找下一辆车；
- 后队出发改到前队归还时刻后即可签联；
- 取消前队一个已登记窗口不影响后队已确认的联。
"""
from __future__ import annotations

import unittest

from app.services.transport_dispatch import (
    DispatchError,
    RequestStatus,
    VoucherStatus,
    registry,
    seed_dispatch_vehicles,
)

JIA = ("08:00", "09:00")   # 甲队：上午 8 点到 9 点
YI = ("08:50", "10:00")    # 乙队：8 点 50 到 10 点，与甲重叠 10 分钟


class TransportDispatchTestBase(unittest.TestCase):
    def setUp(self) -> None:
        registry.reset()
        seed_dispatch_vehicles()
        # 车队：闽A·B001 中巴19座（唯一可调度中巴）、大巴维修中、轿车4座
        self.bus = registry.vehicles[1]
        self.coach = registry.vehicles[2]
        self.sedan = registry.vehicles[3]


class TestVehicleScreening(TransportDispatchTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.req = registry.create_request("甲救援队", 15, [JIA])

    def test_screening_filters_by_seats_and_availability(self):
        """人数与可调度状态先过滤：大巴维修、轿车坐不下，只有中巴入选。"""
        result = registry.search_vehicles(self.req.id, 15, [JIA])
        plates = [v["plate"] for v in result["candidates"]]
        self.assertEqual(plates, ["闽A·B001"])
        rejected = {v["plate"]: v["reason"] for v in result["rejected"]}
        self.assertIn("不可调度", rejected["闽A·D002"])
        self.assertIn("少于需求 15 人", rejected["闽A·C003"])

    def test_search_keeps_time_conditions_on_request(self):
        """筛选条件回写申请，切页/断线后仍保留当前起止时刻。"""
        registry.search_vehicles(self.req.id, 15, [JIA])
        saved = self.req.last_search
        self.assertEqual(saved["people"], 15)
        self.assertEqual(saved["windows"][0]["start"][11:], "08:00")
        self.assertEqual(saved["windows"][0]["end"][11:], "09:00")

    def test_invalid_window_rejected(self):
        with self.assertRaises(DispatchError):
            registry.create_request("丙救援队", 5, [("10:00", "10:00")])


class TestOverlapVoucherConflict(TransportDispatchTestBase):
    def test_overlapping_windows_cannot_share_minibus(self):
        """甲返程与乙出动重叠 10 分钟：乙签联必须被拒并指出冲突时段。"""
        jia = registry.create_request("甲救援队", 15, [JIA])
        voucher_jia = registry.issue_voucher(jia.id, self.bus.id)
        self.assertEqual(voucher_jia.plate, "闽A·B001")
        self.assertEqual(voucher_jia.seats_locked, 19)  # 联上认实际可坐人数

        yi = registry.create_request("乙救援队", 12, [YI])
        # 乙搜索时中巴已落选，落选原因含 08:50–09:00 的实际交集
        search = registry.search_vehicles(yi.id, 12, [YI])
        self.assertEqual(search["candidates"], [])
        rejected_bus = next(v for v in search["rejected"]
                            if v["plate"] == "闽A·B001")
        self.assertTrue(rejected_bus["conflicts"])
        conflict = rejected_bus["conflicts"][0]
        self.assertEqual(conflict["conflict_window"]["start"][11:], "08:50")
        self.assertEqual(conflict["conflict_window"]["end"][11:], "09:00")
        self.assertEqual(conflict["owner_team"], "甲救援队")

        # 即使绕过筛选直接签联，领域层同样拒绝
        with self.assertRaises(DispatchError) as ctx:
            registry.issue_voucher(yi.id, self.bus.id)
        self.assertIn("08:50–09:00", str(ctx.exception))

    def test_adjacent_windows_do_not_conflict(self):
        """端点相接不冲突：甲 9:00 归还，乙 9:00 出发可以同车。"""
        jia = registry.create_request("甲救援队", 15, [JIA])
        registry.issue_voucher(jia.id, self.bus.id)
        yi = registry.create_request("乙救援队", 12, [("09:00", "10:00")])
        result = registry.search_vehicles(yi.id, 12, [("09:00", "10:00")])
        self.assertIn("闽A·B001", [v["plate"] for v in result["candidates"]])
        voucher_yi = registry.issue_voucher(yi.id, self.bus.id)
        self.assertEqual(voucher_yi.status, VoucherStatus.HELD)


class TestDisconnectRestore(TransportDispatchTestBase):
    def test_restore_brings_back_held_qualification(self):
        """断线后恢复发车申请，应带回本次调度取得的中巴使用资格。"""
        jia = registry.create_request("甲救援队", 15, [JIA])
        voucher = registry.issue_voucher(jia.id, self.bus.id)

        # 模拟断线：只凭 request_id 恢复（新的调用上下文，内存状态仍在服务端）
        restored = registry.restore_request(jia.id)
        self.assertEqual(len(restored["retained_vouchers"]), 1)
        self.assertEqual(restored["retained_vouchers"][0]["id"], voucher.id)
        self.assertEqual(restored["retained_vouchers"][0]["plate"], "闽A·B001")
        self.assertIn("带回 1 张有效时段用车联", restored["message"])
        # 恢复后可直接凭联确认出动
        record = registry.confirm_dispatch(jia.id, voucher.id)
        self.assertEqual(record.plate, "闽A·B001")
        self.assertEqual(jia.status, RequestStatus.DISPATCHED)


class TestCancellationAndVoidVoucher(TransportDispatchTestBase):
    def test_cancelled_team_cannot_reclaim_released_slot(self):
        """甲取消后时段让给乙；甲持原联不能把时段要回来。"""
        jia = registry.create_request("甲救援队", 15, [JIA])
        voucher_jia = registry.issue_voucher(jia.id, self.bus.id)
        registry.cancel_request(jia.id)
        self.assertEqual(voucher_jia.status, VoucherStatus.VOID)

        # 乙在甲释放出的时段取得同一辆中巴
        yi = registry.create_request("乙救援队", 12, [JIA])
        voucher_yi = registry.issue_voucher(yi.id, self.bus.id)
        self.assertEqual(voucher_yi.status, VoucherStatus.HELD)

        # 甲拿着已作废的原联要求恢复占用 → 拒绝
        with self.assertRaises(DispatchError) as ctx:
            registry.reclaim_with_void_voucher(voucher_jia.id)
        self.assertIn("已作废", str(ctx.exception))
        self.assertIn("不能凭原联要回", str(ctx.exception))
        # 乙的联不受影响
        self.assertEqual(voucher_yi.status, VoucherStatus.HELD)

    def test_cancel_one_window_keeps_other_team_dispatch(self):
        """取消前队已登记的一个窗口，回原申请确认不影响后队的确认。"""
        # 甲登记两个窗口，其中 11:00–12:00 与乙完全不相交
        jia = registry.create_request("甲救援队", 15, [JIA, ("11:00", "12:00")])
        registry.issue_voucher(jia.id, self.bus.id)  # 联绑定第一个窗口
        registry.confirm_dispatch(jia.id, jia.vouchers[0].id)

        yi = registry.create_request("乙救援队", 12, [("09:00", "10:00")])
        voucher_yi = registry.issue_voucher(yi.id, self.bus.id)
        record_yi = registry.confirm_dispatch(yi.id, voucher_yi.id)
        self.assertEqual(record_yi.plate, "闽A·B001")

        # 取消甲的第二个窗口（未持联、与乙无关）
        result = registry.cancel_window(jia.id, 1)
        self.assertIsNone(result)
        # 乙的出动记录与联仍然有效
        self.assertEqual(voucher_yi.status, VoucherStatus.CONSUMED)
        self.assertIn(record_yi.id, registry.records)

    def test_cancel_held_window_releases_slot_for_next_team(self):
        """取消持联窗口会释放时段，后队重新查询即可拿到同一辆车。"""
        jia = registry.create_request("甲救援队", 15, [JIA])
        voucher_jia = registry.issue_voucher(jia.id, self.bus.id)
        registry.cancel_window(jia.id, 0)
        self.assertEqual(voucher_jia.status, VoucherStatus.VOID)
        self.assertIn("窗口 08:00–09:00 已取消", voucher_jia.void_reason)

        yi = registry.create_request("乙救援队", 12, [JIA])
        search = registry.search_vehicles(yi.id, 12, [JIA])
        self.assertIn("闽A·B001", [v["plate"] for v in search["candidates"]])


class TestLostQualificationFlow(TransportDispatchTestBase):
    def test_lost_qualification_returns_to_screening_with_conditions(self):
        """确认时发现资格失效：报错打回，带原时间条件重查能找到下一辆车。"""
        jia = registry.create_request("甲救援队", 15, [JIA])
        voucher_jia = registry.issue_voucher(jia.id, self.bus.id)

        # 乙在另一辆车先登记了与甲完全重叠的占用（模拟持联期间资源变化）
        yi = registry.create_request("乙救援队", 15, [JIA])
        intruder = registry.inject_occupancy(yi.id, self.bus.id, JIA)

        # 甲确认时复核冲突，联被作废、申请回到待发车
        with self.assertRaises(DispatchError) as ctx:
            registry.confirm_dispatch(jia.id, voucher_jia.id)
        self.assertIn("用车资格已失效", str(ctx.exception))
        self.assertEqual(voucher_jia.status, VoucherStatus.VOID)
        self.assertEqual(jia.status, RequestStatus.DRAFT)

        # 甲保留原起止时刻与人数重新查询：中巴落选且说明冲突时段
        search = registry.search_vehicles(jia.id, 15, [JIA])
        rejected_bus = next(v for v in search["rejected"]
                            if v["plate"] == "闽A·B001")
        self.assertEqual(
            rejected_bus["conflicts"][0]["conflict_window"]["start"][11:], "08:00")

    def test_adjust_later_team_start_to_earlier_return(self):
        """先核实际能开走的车，再把后队出发改到前队归还时刻即可签联。"""
        jia = registry.create_request("甲救援队", 15, [JIA])
        registry.issue_voucher(jia.id, self.bus.id)
        registry.confirm_dispatch(jia.id, jia.vouchers[0].id)

        yi = registry.create_request("乙救援队", 12, [YI])
        # 原 08:50 出发查不到可用车
        self.assertEqual(registry.search_vehicles(yi.id, 12, [YI])["candidates"], [])
        # 出发改到甲的归还时刻 09:00，返程 10:00 保留
        voucher_yi = registry.adjust_start_to_return(yi.id, self.bus.id, "09:00")
        self.assertEqual(voucher_yi.window.start.strftime("%H:%M"), "09:00")
        self.assertEqual(voucher_yi.window.end.strftime("%H:%M"), "10:00")
        record = registry.confirm_dispatch(yi.id, voucher_yi.id)
        self.assertEqual(record.plate, "闽A·B001")


class TestVoucherLifecycle(TransportDispatchTestBase):
    def test_reissue_voids_previous_held_voucher(self):
        """同一申请改选车辆时，旧联作废，新联生效。"""
        req = registry.create_request("甲救援队", 8, [JIA])
        first = registry.issue_voucher(req.id, self.bus.id)
        second = registry.issue_voucher(req.id, self.bus.id)  # 同时段重选
        self.assertEqual(first.status, VoucherStatus.VOID)
        self.assertEqual(second.status, VoucherStatus.HELD)
        # 只有新联能消费
        with self.assertRaises(DispatchError):
            registry.confirm_dispatch(req.id, first.id)
        registry.confirm_dispatch(req.id, second.id)

    def test_consumed_voucher_cannot_reuse(self):
        req = registry.create_request("甲救援队", 8, [JIA])
        voucher = registry.issue_voucher(req.id, self.bus.id)
        registry.confirm_dispatch(req.id, voucher.id)
        with self.assertRaises(DispatchError):
            registry.confirm_dispatch(req.id, voucher.id)

    def test_cancel_dispatched_request_rejected(self):
        req = registry.create_request("甲救援队", 8, [JIA])
        voucher = registry.issue_voucher(req.id, self.bus.id)
        registry.confirm_dispatch(req.id, voucher.id)
        with self.assertRaises(DispatchError):
            registry.cancel_request(req.id)


if __name__ == "__main__":
    unittest.main()
