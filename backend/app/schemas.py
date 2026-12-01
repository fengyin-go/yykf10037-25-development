"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class TimeWindowPayload(BaseModel):
    start: str = Field(..., description="出发/占用开始时刻，HH:MM 或完整 ISO 时刻")
    end: str = Field(..., description="归还/占用结束时刻，HH:MM 或完整 ISO 时刻")


class DispatchRequestPayload(BaseModel):
    team: str = Field(..., description="救援队名称")
    people: int = Field(..., gt=0, description="出动人数")
    windows: list[TimeWindowPayload] = Field(..., min_length=1,
                                             description="出动/返程时段窗口，可登记多个")


class VehicleSearchPayload(BaseModel):
    request_id: int
    people: int = Field(..., gt=0)
    windows: list[TimeWindowPayload] | None = None


class VoucherIssuePayload(BaseModel):
    request_id: int
    vehicle_id: int
    windows: list[TimeWindowPayload] | None = None


class DispatchConfirmPayload(BaseModel):
    request_id: int
    voucher_id: int


class WindowCancelPayload(BaseModel):
    request_id: int
    window_index: int = Field(..., ge=0)


class AdjustStartPayload(BaseModel):
    request_id: int
    vehicle_id: int
    new_start: str = Field(..., description="调整后的出发时刻，HH:MM 或完整 ISO 时刻")
