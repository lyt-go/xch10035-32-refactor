"""施肥方案领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

“确认效果”保持原有意义（已施肥 → 效果良好）；当请求携带土检交接范围与实际
采用样本时，额外按交接单核对范围、登记样本有效结论和唯一领用回执，办理依据
收拢到土检交接聚合服务。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.soil_handover import payload_has_adoption, soil_handover_service


class FertilizerPlanService(BaseModuleService):
    MODULE = "fertilizer_plan"
    ENTITY = "施肥记录"
    OPERATION_TERM = "确认效果"
    ACTION_HOLD = None
    LIST_FIELDS = ["施肥编号", "古树编号", "肥料类型", "施肥量", "施肥方式", "施肥时间", "操作人", "备注说明"]
    REQUIRED_FIELDS = ["施肥编号", "古树编号", "肥料类型"]
    STATUS_ORDER = ["已施肥", "效果良好", "效果不佳", "已调整"]
    ACTION_RULES = {"确认效果": "效果良好", "标记不佳": "效果不佳", "调整方案": "已调整"}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is not None:
            # 保留土检交接关联等扩展字段（原 LIST_FIELDS 行为不变）。
            for key, value in values.items():
                if key not in self.LIST_FIELDS and value not in (None, ""):
                    entry[key] = value
            entry.setdefault("采用样本", [])
            entry.setdefault("adopted_samples", [])
        return entry, missing

    def run_action(
        self, entry_id: int, action: str, payload: Any = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "确认效果" and payload_has_adoption(payload):
            return soil_handover_service.confirm_effect_adoption(entry_id, payload)
        return super().run_action(entry_id, action, payload)
