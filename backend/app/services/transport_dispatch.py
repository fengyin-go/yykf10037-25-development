"""交通调度·时段用车联领域。

救援队按「人数 + 出动/返程时段」检索实际可开走的车辆，选中后由调度台签发
时段用车联（绑定车牌与实际可坐人数），队伍凭联确认出动。核心规则：

- 车辆按 车牌、实际可坐人数、车辆类型、可调度状态 建档。
- 两队所需占用时间有交集时，同一辆车不能都出动：签发/确认时做占用冲突校验，
  冲突信息必须指出具体落在哪个时段。
- 用车联是资格凭证：持联 = 拿到该车牌该时段的占用资格；消费联 = 确认出动；
  取消窗口或队伍取消会让联作废，作废的联不能把已让给别队的时段要回来。
- 断线重连按发车申请恢复，服务端持久该申请已取得的用车联资格。
- 筛选条件（起止时刻、人数）由调用方（前端页面）保留；本服务保证重新查询时
  对失去资格的车辆说明实际冲突时段。

时间采用半开区间 [出发时刻, 归还时刻)：端点相接（甲 9:00 归还、乙 9:00 出发）
不算冲突，只要有一分钟重叠即冲突。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from itertools import count
from typing import Any

# 场景固定在 2026-12-01，前端只传 HH:MM，服务端补成完整时刻。
SCENARIO_DATE = "2026-12-01"
TIME_FMT = "%Y-%m-%dT%H:%M"


def _parse(value: str) -> datetime:
    """兼容 HH:MM 与完整 ISO 时刻两种入参。"""
    text = value.strip()
    if len(text) == 5:  # HH:MM
        text = f"{SCENARIO_DATE}T{text}"
    return datetime.strptime(text, TIME_FMT)


def fmt(moment: datetime) -> str:
    return moment.strftime(TIME_FMT)


def overlaps(start_a: datetime, end_a: datetime,
             start_b: datetime, end_b: datetime) -> bool:
    """半开区间是否存在非空交集。"""
    return start_a < end_b and start_b < end_a


def intersect(start_a: datetime, end_a: datetime,
              start_b: datetime, end_b: datetime) -> tuple[datetime, datetime]:
    """两个区间的实际交集，调用前应先确认 overlaps。"""
    return max(start_a, start_b), min(end_a, end_b)


class RequestStatus(str, Enum):
    DRAFT = "待发车"          # 申请已登记，尚未取得用车联
    HELD = "已取得用车联"     # 已持联，等待确认出动
    DISPATCHED = "已出动"     # 已消费用车联确认出动
    CANCELLED = "已取消"      # 队伍取消申请


class VoucherStatus(str, Enum):
    HELD = "持有中"           # 有效资格，可消费确认
    CONSUMED = "已消费"       # 已用于确认出动
    VOID = "已作废"           # 窗口取消或队伍取消，资格失效


class DispatchError(Exception):
    """领域规则被违反时抛出，消息面向值班员直接可读。"""


@dataclass
class TimeWindow:
    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise DispatchError("归还时刻必须晚于出发时刻")

    def as_dict(self) -> dict[str, str]:
        return {"start": fmt(self.start), "end": fmt(self.end)}


@dataclass
class Vehicle:
    id: int
    plate: str                 # 车牌
    vehicle_type: str          # 车辆类型（中巴/大巴/轿车…）
    seats: int                 # 实际可坐人数
    available: bool = True     # 是否可调度（维修/封存则 False）
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "plate": self.plate,
            "vehicle_type": self.vehicle_type,
            "seats": self.seats,
            "available": self.available,
            "note": self.note,
        }


@dataclass
class Voucher:
    """时段用车联：某队伍对某车牌在某时段的占用资格。"""
    id: int
    request_id: int
    team: str
    vehicle_id: int
    plate: str
    seats_locked: int          # 签联时车辆的实际可坐人数快照
    window: TimeWindow
    status: VoucherStatus = VoucherStatus.HELD
    void_reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "request_id": self.request_id,
            "team": self.team,
            "vehicle_id": self.vehicle_id,
            "plate": self.plate,
            "seats_locked": self.seats_locked,
            "window": self.window.as_dict(),
            "status": self.status.value,
            "void_reason": self.void_reason,
        }


@dataclass
class DispatchRequest:
    """救援队发车申请：人数 + 一个或多个占用窗口。"""
    id: int
    team: str
    people: int
    windows: list[TimeWindow]
    status: RequestStatus = RequestStatus.DRAFT
    cancelled: bool = False
    vouchers: list[Voucher] = field(default_factory=list)
    dispatch_record_id: int | None = None
    last_search: dict[str, Any] | None = None  # 最近一次筛选条件（断线恢复用）

    def active_vouchers(self) -> list[Voucher]:
        return [v for v in self.vouchers if v.status != VoucherStatus.VOID]

    def held_vouchers(self) -> list[Voucher]:
        return [v for v in self.vouchers if v.status == VoucherStatus.HELD]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "team": self.team,
            "people": self.people,
            "windows": [w.as_dict() for w in self.windows],
            "status": self.status.value,
            "cancelled": self.cancelled,
            "vouchers": [v.as_dict() for v in self.vouchers],
            "dispatch_record_id": self.dispatch_record_id,
            "last_search": self.last_search,
        }


@dataclass
class DispatchRecord:
    """确认出动后留痕的实际发车记录。"""
    id: int
    request_id: int
    team: str
    vehicle_id: int
    plate: str
    people: int
    windows: list[TimeWindow]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "request_id": self.request_id,
            "team": self.team,
            "vehicle_id": self.vehicle_id,
            "plate": self.plate,
            "people": self.people,
            "windows": [w.as_dict() for w in self.windows],
        }


class DispatchRegistry:
    """内存仓库：车辆、发车申请、用车联、出动记录全部在此持久（进程内）。"""

    def __init__(self) -> None:
        self.vehicles: dict[int, Vehicle] = {}
        self.requests: dict[int, DispatchRequest] = {}
        self.records: dict[int, DispatchRecord] = {}
        self._vehicle_seq = count(1)
        self._request_seq = count(1)
        self._voucher_seq = count(1)
        self._record_seq = count(1)

    def reset(self) -> None:
        self.__init__()

    # ---- 车辆建档 -------------------------------------------------------
    def register_vehicle(self, plate: str, vehicle_type: str, seats: int,
                         *, available: bool = True, note: str = "") -> Vehicle:
        if seats <= 0:
            raise DispatchError("实际可坐人数必须为正整数")
        if any(v.plate == plate for v in self.vehicles.values()):
            raise DispatchError(f"车牌 {plate} 已建档，不能重复登记")
        vehicle = Vehicle(
            id=next(self._vehicle_seq), plate=plate, vehicle_type=vehicle_type,
            seats=seats, available=available, note=note,
        )
        self.vehicles[vehicle.id] = vehicle
        return vehicle

    def get_vehicle(self, vehicle_id: int) -> Vehicle:
        vehicle = self.vehicles.get(vehicle_id)
        if vehicle is None:
            raise DispatchError(f"车辆 {vehicle_id} 不存在或已退场")
        return vehicle

    def get_request(self, request_id: int) -> DispatchRequest:
        req = self.requests.get(request_id)
        if req is None:
            raise DispatchError(f"发车申请 {request_id} 不存在")
        return req

    def get_voucher(self, voucher_id: int) -> Voucher:
        for req in self.requests.values():
            for voucher in req.vouchers:
                if voucher.id == voucher_id:
                    return voucher
        raise DispatchError(f"时段用车联 {voucher_id} 不存在")

    # ---- 发车申请 -------------------------------------------------------
    def create_request(self, team: str, people: int,
                       windows: list[tuple[str, str]]) -> DispatchRequest:
        if not team.strip():
            raise DispatchError("队伍名称不能为空")
        if people <= 0:
            raise DispatchError("出动人数必须为正整数")
        if not windows:
            raise DispatchError("至少登记一个出动/返程时段窗口")
        parsed = [TimeWindow(_parse(start), _parse(end)) for start, end in windows]
        req = DispatchRequest(
            id=next(self._request_seq), team=team.strip(),
            people=people, windows=parsed,
        )
        self.requests[req.id] = req
        return req

    def replace_windows(self, req: DispatchRequest,
                        windows: list[tuple[str, str]]) -> list[TimeWindow]:
        """调整申请的起止时刻（保留人数等其它条件）。"""
        if not windows:
            raise DispatchError("至少保留一个出动/返程时段窗口")
        return [TimeWindow(_parse(start), _parse(end)) for start, end in windows]

    # ---- 占用来源：有效用车联 + 已出动记录 ------------------------------
    def _occupancies(self, exclude_request_id: int | None = None
                     ) -> list[tuple[int, str, TimeWindow, int]]:
        """返回 (vehicle_id, plate, 窗口, 来源申请id)，仅含仍占车的资格。"""
        result: list[tuple[int, str, TimeWindow, int]] = []
        for req in self.requests.values():
            if req.id == exclude_request_id:
                continue
            for voucher in req.active_vouchers():  # 持有中 + 已消费都占车
                result.append((voucher.vehicle_id, voucher.plate,
                               voucher.window, req.id))
        for record in self.records.values():
            if record.request_id == exclude_request_id:
                continue
            for window in record.windows:
                result.append((record.vehicle_id, record.plate,
                               window, record.request_id))
        # 同一物理占用可能因联+记录重复，按车牌+窗口去重（排除已先做，避免
        # 本申请自己的占用把别人同时段的外来占用顶掉）
        dedup: dict[tuple[int, str, str, str], tuple[int, str, TimeWindow, int]] = {}
        for vehicle_id, plate, window, req_id in result:
            key = (vehicle_id, plate, fmt(window.start), fmt(window.end))
            dedup.setdefault(key, (vehicle_id, plate, window, req_id))
        return list(dedup.values())

    def conflicts_for(self, vehicle_id: int, windows: list[TimeWindow],
                      exclude_request_id: int | None = None
                      ) -> list[dict[str, Any]]:
        """列出这辆车在给定窗口上的实际冲突，精确到交集时段。"""
        found: list[dict[str, Any]] = []
        for occ_vehicle, plate, occ_window, owner_req in self._occupancies(exclude_request_id):
            if occ_vehicle != vehicle_id:
                continue
            for win in windows:
                if overlaps(win.start, win.end, occ_window.start, occ_window.end):
                    ix_start, ix_end = intersect(
                        win.start, win.end, occ_window.start, occ_window.end)
                    owner = self.requests.get(owner_req)
                    found.append({
                        "plate": plate,
                        "owner_request_id": owner_req,
                        "owner_team": owner.team if owner else "未知队伍",
                        "occupied_window": occ_window.as_dict(),
                        "conflict_window": {
                            "start": fmt(ix_start), "end": fmt(ix_end),
                        },
                    })
        return found

    # ---- 筛选：按人数与出动时间检索可用车 -------------------------------
    def search_vehicles(self, request_id: int,
                        people: int,
                        windows: list[tuple[str, str]] | None = None
                        ) -> dict[str, Any]:
        """按 人数 + 时段 检索。

        返回可用候选与落选车辆；落选必须说明原因，时段冲突要给出实际交集时段。
        筛选条件回写到申请上，断线恢复/切页回来时沿用。
        """
        req = self.get_request(request_id)
        if req.cancelled:
            raise DispatchError("该队伍已取消发车申请，不能再检索车辆")
        target_windows = (
            self.replace_windows(req, windows) if windows else list(req.windows)
        )
        req.last_search = {
            "people": people,
            "windows": [w.as_dict() for w in target_windows],
        }
        candidates: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for vehicle in self.vehicles.values():
            base = vehicle.as_dict()
            if not vehicle.available:
                rejected.append({**base, "reason": "车辆维修/封存，当前不可调度",
                                 "conflicts": []})
                continue
            if vehicle.seats < people:
                rejected.append({
                    **base,
                    "reason": f"实际可坐 {vehicle.seats} 人，少于需求 {people} 人",
                    "conflicts": [],
                })
                continue
            conflicts = self.conflicts_for(
                vehicle.id, target_windows, exclude_request_id=req.id)
            if conflicts:
                rejected.append({
                    **base,
                    "reason": "所需占用时段与其他队伍的用车联冲突",
                    "conflicts": conflicts,
                })
            else:
                candidates.append(base)
        return {
            "request_id": req.id,
            "team": req.team,
            "people": people,
            "windows": [w.as_dict() for w in target_windows],
            "candidates": candidates,
            "rejected": rejected,
        }

    # ---- 选中车辆 → 签发时段用车联 --------------------------------------
    def issue_voucher(self, request_id: int, vehicle_id: int,
                      windows: list[tuple[str, str]] | None = None) -> Voucher:
        req = self.get_request(request_id)
        if req.cancelled:
            raise DispatchError("该队伍已取消发车申请，持原联也不能再取得用车资格")
        if req.status == RequestStatus.DISPATCHED:
            raise DispatchError("申请已确认出动，无需重复签发用车联")
        vehicle = self.get_vehicle(vehicle_id)
        target_windows = (
            self.replace_windows(req, windows) if windows else list(req.windows)
        )
        if not vehicle.available:
            raise DispatchError(f"{vehicle.plate} 当前不可调度（{vehicle.note or '维修/封存'}）")
        if vehicle.seats < req.people:
            raise DispatchError(
                f"{vehicle.plate} 实际可坐 {vehicle.seats} 人，坐不下 {req.people} 人")
        conflicts = self.conflicts_for(
            vehicle.id, target_windows, exclude_request_id=req.id)
        if conflicts:
            detail = "；".join(
                f"与{c['owner_team']}的用车联在 "
                f"{c['conflict_window']['start'][11:]}–{c['conflict_window']['end'][11:]} 冲突"
                for c in conflicts
            )
            raise DispatchError(
                f"{vehicle.plate} 在申请时段已被占用：{detail}。两队占用时间有交集，不能都出动这辆车")
        # 资格成立：旧联若有（改派/重选）先作废，再签发新联
        for old in req.held_vouchers():
            old.status = VoucherStatus.VOID
            old.void_reason = "改选车辆，原用车联作废"
        voucher = Voucher(
            id=next(self._voucher_seq), request_id=req.id, team=req.team,
            vehicle_id=vehicle.id, plate=vehicle.plate,
            seats_locked=vehicle.seats, window=target_windows[0],
        )
        req.vouchers.append(voucher)
        req.windows = target_windows
        req.status = RequestStatus.HELD
        return voucher

    # ---- 消费用车联 → 确认出动 ------------------------------------------
    def confirm_dispatch(self, request_id: int, voucher_id: int) -> DispatchRecord:
        req = self.get_request(request_id)
        if req.cancelled:
            raise DispatchError("该队伍已取消发车申请，不能确认出动")
        voucher = self.get_voucher(voucher_id)
        if voucher.request_id != req.id:
            raise DispatchError("用车联不属于该发车申请，不能消费")
        if voucher.status == VoucherStatus.VOID:
            raise DispatchError(
                f"用车联已作废（{voucher.void_reason or '资格已释放'}），"
                "请带原起止时刻条件回筛选列表重新找车")
        if voucher.status == VoucherStatus.CONSUMED:
            raise DispatchError("用车联已消费，车辆已出动")
        # 确认前再核一次占用，防止持联期间窗口被外部改动造成双重出动
        conflicts = self.conflicts_for(
            voucher.vehicle_id, [voucher.window], exclude_request_id=req.id)
        if conflicts:
            voucher.status = VoucherStatus.VOID
            voucher.void_reason = "确认时复核发现时段冲突，资格失效"
            req.status = RequestStatus.DRAFT
            c = conflicts[0]
            raise DispatchError(
                f"车辆 {voucher.plate} 的用车资格已失效：与 {c['owner_team']} 在 "
                f"{c['conflict_window']['start'][11:]}–{c['conflict_window']['end'][11:]} "
                "存在时段冲突，请回筛选列表重新查询下一辆合适的车")
        vehicle = self.get_vehicle(voucher.vehicle_id)
        if not vehicle.available:
            voucher.status = VoucherStatus.VOID
            voucher.void_reason = "车辆转为不可调度"
            req.status = RequestStatus.DRAFT
            raise DispatchError(f"{vehicle.plate} 已不可调度，请重新筛选车辆")
        record = DispatchRecord(
            id=next(self._record_seq), request_id=req.id, team=req.team,
            vehicle_id=vehicle.id, plate=vehicle.plate, people=req.people,
            windows=list(req.windows),
        )
        self.records[record.id] = record
        voucher.status = VoucherStatus.CONSUMED
        req.status = RequestStatus.DISPATCHED
        req.dispatch_record_id = record.id
        return record

    # ---- 取消一个登记窗口 -----------------------------------------------
    def cancel_window(self, request_id: int, window_index: int) -> Voucher | None:
        """取消申请里已登记的某个时段窗口；若该窗口正持联则联作废、资格释放。"""
        req = self.get_request(request_id)
        if not (0 <= window_index < len(req.windows)):
            raise DispatchError("窗口序号不存在")
        removed = req.windows.pop(window_index)
        released: Voucher | None = None
        for voucher in req.held_vouchers():
            if (fmt(voucher.window.start) == fmt(removed.start)
                    and fmt(voucher.window.end) == fmt(removed.end)):
                voucher.status = VoucherStatus.VOID
                voucher.void_reason = (
                    f"登记窗口 {fmt(removed.start)[11:]}–{fmt(removed.end)[11:]} 已取消，时段释放")
                released = voucher
        if not req.windows:
            # 全部窗口都没了，申请回到待发车；否则仍持其它联则保持持联
            req.status = RequestStatus.DRAFT
        elif not req.held_vouchers() and req.status != RequestStatus.DISPATCHED:
            req.status = RequestStatus.DRAFT
        return released

    # ---- 队伍取消申请 ---------------------------------------------------
    def cancel_request(self, request_id: int) -> DispatchRequest:
        req = self.get_request(request_id)
        if req.status == RequestStatus.DISPATCHED:
            raise DispatchError("车辆已出动，不能取消发车申请，请走归建流程")
        for voucher in req.active_vouchers():
            voucher.status = VoucherStatus.VOID
            voucher.void_reason = "队伍取消发车申请，用车资格全部释放"
        req.cancelled = True
        req.status = RequestStatus.CANCELLED
        return req

    # ---- 断线恢复：带回本次调度已取得的用车联 ----------------------------
    def restore_request(self, request_id: int) -> dict[str, Any]:
        req = self.get_request(request_id)
        held = req.held_vouchers()
        return {
            "request": req.as_dict(),
            "retained_vouchers": [v.as_dict() for v in held],
            "message": (
                f"已恢复 {req.team} 的发车申请，带回 {len(held)} 张有效时段用车联"
                if held else
                f"已恢复 {req.team} 的发车申请，当前无有效用车联，请重新筛选车辆"
            ),
            "cancelled": req.cancelled,
        }

    # ---- 外部补偿占用（并发/数据修复场景）-------------------------------
    def inject_occupancy(self, owner_request_id: int, vehicle_id: int,
                         window: tuple[str, str]) -> Voucher:
        """登记一笔外来占用（如其他终端已先签发、断线期间补录）。

        不走冲突校验，用于表达「本申请持联期间车辆已被别人拿走」的现实，
        让 confirm_dispatch 的二次复核能据此作废旧联。
        """
        owner = self.get_request(owner_request_id)
        vehicle = self.get_vehicle(vehicle_id)
        voucher = Voucher(
            id=next(self._voucher_seq), request_id=owner.id, team=owner.team,
            vehicle_id=vehicle.id, plate=vehicle.plate,
            seats_locked=vehicle.seats,
            window=TimeWindow(_parse(window[0]), _parse(window[1])),
        )
        owner.vouchers.append(voucher)
        return voucher

    # ---- 持作废联尝试要回时段：必须被拒绝 --------------------------------
    def reclaim_with_void_voucher(self, voucher_id: int) -> Voucher:
        voucher = self.get_voucher(voucher_id)
        if voucher.status != VoucherStatus.VOID:
            raise DispatchError("该用车联仍有效，无需找回")
        owner = next((r for r in self.requests.values()
                      if any(v.id == voucher_id for v in r.vouchers)), None)
        team = owner.team if owner else voucher.team
        raise DispatchError(
            f"{team} 的用车联已作废（{voucher.void_reason or '资格已释放'}），"
            f"车牌 {voucher.plate} 在 {fmt(voucher.window.start)[11:]}–"
            f"{fmt(voucher.window.end)[11:]} 的时段已让给其他队伍，不能凭原联要回")

    # ---- 把后队出发改到前队归还时刻 --------------------------------------
    def adjust_start_to_return(self, request_id: int, vehicle_id: int,
                               new_start: str) -> Voucher:
        """在保留人数与返程时刻的前提下，把出发时刻改到指定车辆可借的时刻。"""
        req = self.get_request(request_id)
        if req.cancelled:
            raise DispatchError("队伍已取消，不能再调整出动时刻")
        if not req.windows:
            raise DispatchError("申请没有可调整的时段窗口")
        start = _parse(new_start)
        adjusted = [TimeWindow(start, win.end) for win in req.windows]
        return self.issue_voucher(request_id, vehicle_id,
                                  [(fmt(w.start), fmt(w.end)) for w in adjusted])

    def snapshot(self) -> dict[str, Any]:
        return {
            "vehicles": [v.as_dict() for v in self.vehicles.values()],
            "requests": [r.as_dict() for r in self.requests.values()],
            "records": [r.as_dict() for r in self.records.values()],
        }


# 进程级单例，路由与测试共用。
registry = DispatchRegistry()


def seed_dispatch_vehicles() -> None:
    """初始化交通调度车队（与种子数据解耦，重复调用安全）。"""
    if registry.vehicles:
        return
    registry.register_vehicle("闽A·B001", "中巴", 19, note="最后一辆可调度中巴")
    registry.register_vehicle("闽A·D002", "大巴", 45, available=False,
                              note="发动机故障维修中")
    registry.register_vehicle("闽A·C003", "轿车", 4, note="指挥通勤备用")


seed_dispatch_vehicles()
