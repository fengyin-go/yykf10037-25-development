"""交通调度·时段用车联路由。

把救援队「发车申请 → 按人数/时段筛选车辆 → 选中签发时段用车联 →
消费用车联确认出动」的全流程暴露成 HTTP 接口。路由层只做参数搬运，
全部业务判断在 services/transport_dispatch.py 的 DispatchRegistry 内。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import (
    AdjustStartPayload,
    DispatchConfirmPayload,
    DispatchRequestPayload,
    VehicleSearchPayload,
    VoucherIssuePayload,
    WindowCancelPayload,
)
from app.services.transport_dispatch import DispatchError, registry

router = APIRouter(prefix="/api/transport-dispatch", tags=["交通调度·时段用车联"])


def _tuples(windows: list[Any] | None) -> list[tuple[str, str]] | None:
    if windows is None:
        return None
    return [(w.start, w.end) for w in windows]


def _run(fn, *args, **kwargs):
    """统一把领域异常翻译成 409，消息原样带回前端展示。"""
    try:
        return fn(*args, **kwargs)
    except DispatchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/vehicles")
def list_vehicles() -> dict[str, Any]:
    """车队台账：车牌、车辆类型、实际可坐人数与可调度状态。"""
    return {"items": [v.as_dict() for v in registry.vehicles.values()]}


@router.post("/requests")
def create_request(payload: DispatchRequestPayload) -> dict[str, Any]:
    """救援队登记发车申请（人数 + 出动/返程时段，可多个窗口）。"""
    req = _run(
        registry.create_request,
        payload.team, payload.people,
        [(w.start, w.end) for w in payload.windows],
    )
    return {"ok": True, "message": "发车申请已登记，等待筛选可用车辆",
            "request": req.as_dict()}


@router.get("/requests/{request_id}")
def get_request(request_id: int) -> dict[str, Any]:
    req = _run(registry.get_request, request_id)
    return {"request": req.as_dict()}


@router.post("/search")
def search_vehicles(payload: VehicleSearchPayload) -> dict[str, Any]:
    """按人数与出动时间检索：返回候选与落选原因（冲突精确到时段）。"""
    return _run(
        registry.search_vehicles,
        payload.request_id, payload.people, _tuples(payload.windows),
    )


@router.post("/vouchers")
def issue_voucher(payload: VoucherIssuePayload) -> dict[str, Any]:
    """实际选中车辆后签发时段用车联，认到车牌和实际可坐人数。"""
    voucher = _run(
        registry.issue_voucher,
        payload.request_id, payload.vehicle_id, _tuples(payload.windows),
    )
    return {"ok": True,
            "message": f"已向 {voucher.team} 签发 {voucher.plate} 的时段用车联",
            "voucher": voucher.as_dict()}


@router.post("/confirm")
def confirm_dispatch(payload: DispatchConfirmPayload) -> dict[str, Any]:
    """队伍消费时段用车联进行出动确认；失资格会被打回筛选列表。"""
    record = _run(registry.confirm_dispatch,
                  payload.request_id, payload.voucher_id)
    return {"ok": True,
            "message": f"{record.team} 已驾驶 {record.plate} 确认出动",
            "record": record.as_dict()}


@router.post("/windows/cancel")
def cancel_window(payload: WindowCancelPayload) -> dict[str, Any]:
    """取消已登记的一个时段窗口；占用该窗口的用车联同步作废。"""
    released = _run(registry.cancel_window,
                    payload.request_id, payload.window_index)
    return {
        "ok": True,
        "message": ("该窗口的用车联已作废，时段已释放"
                    if released else "窗口已取消，未关联有效用车联"),
        "released_voucher": released.as_dict() if released else None,
        "request": registry.get_request(payload.request_id).as_dict(),
    }


@router.post("/requests/{request_id}/cancel")
def cancel_request(request_id: int) -> dict[str, Any]:
    """队伍取消申请：全部用车联作废，已让给别队的时段不可追回。"""
    req = _run(registry.cancel_request, request_id)
    return {"ok": True, "message": "发车申请已取消，用车资格全部释放",
            "request": req.as_dict()}


@router.get("/requests/{request_id}/restore")
def restore_request(request_id: int) -> dict[str, Any]:
    """断线恢复：带回本次调度曾取得的中巴（车辆）使用资格。"""
    return _run(registry.restore_request, request_id)


@router.post("/adjust-start")
def adjust_start(payload: AdjustStartPayload) -> dict[str, Any]:
    """把后队出发改到前队归还时刻（保留人数与返程条件）后重新签联。"""
    voucher = _run(registry.adjust_start_to_return,
                   payload.request_id, payload.vehicle_id, payload.new_start)
    return {"ok": True,
            "message": ("出发时刻已调整至前车归还时刻，时段不再冲突，"
                        f"已签发 {voucher.plate} 的用车联"),
            "voucher": voucher.as_dict()}


@router.post("/vouchers/{voucher_id}/reclaim")
def reclaim_voucher(voucher_id: int) -> dict[str, Any]:
    """持作废联尝试要回时段：领域层必然拒绝，接口返回 409。"""
    _run(registry.reclaim_with_void_voucher, voucher_id)
    return {"ok": True}  # 理论上不会走到，reclaim 永远抛错
