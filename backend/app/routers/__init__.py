"""业务路由汇总：专用交接路由与跨模块路由必须优先注册，避免被动态/{module}路由抢先匹配。"""
from __future__ import annotations

from app.routers import soil_handover, cross_module, resource

ROUTERS = [soil_handover, cross_module, resource]
