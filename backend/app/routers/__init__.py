"""业务路由汇总：交通调度时段用车联路由 + 通用资源路由 + 跨模块协同路由。

transport_dispatch 必须排在 resource 之前：它的固定前缀 /api/transport-dispatch/...
否则会被通用路由 /api/{module}/{entry_id} 抢先匹配（vehicles 被当成 entry_id）。
"""
from __future__ import annotations

from app.routers import cross_module, resource, transport_dispatch

ROUTERS = [transport_dispatch, resource, cross_module]