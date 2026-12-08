"""土壤检测领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

取样交接（S44/S45 同根区交接 CSV、有机质更正签收、领用回执）收拢到
``soil_handover`` 领域服务；本模块的日常查询、导出和原有状态动作保持原样。
"""
from __future__ import annotations

from typing import Any

from app.store import store
from app.services.base import BaseModuleService
from app.services.soil_handover import soil_handover_service


class SoilTestService(BaseModuleService):
    MODULE = "soil_test"
    ENTITY = "检测记录"
    OPERATION_TERM = "确认达标"
    ACTION_HOLD = None
    LIST_FIELDS = ["检测编号", "古树编号", "有机质含量", "pH值", "速效氮", "速效磷", "检测人", "检测日期"]
    REQUIRED_FIELDS = ["检测编号", "古树编号", "有机质含量"]
    STATUS_ORDER = ["已检测", "养分达标", "养分不足", "已改良"]
    ACTION_RULES = {"确认达标": "养分达标", "标记不足": "养分不足", "改良完成": "已改良"}
    NEGATIVE_ACTIONS = []

    # 交接相关动作走土检交接领域服务；动作名兼容中文业务说法。
    CORRECTION_ACTIONS = {"更正有机质", "有机质更正", "更正含量", "实验室更正"}
    SIGN_ACTIONS = {"签收更正", "签收有机质更正", "确认更正签收", "土检签收"}

    def get_entry(self, entry_id: int | str) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is not None:
            return entry
        # 允许直接用样本编号（S44/S45）查原登记
        code = str(entry_id)
        return next(
            (row for row in store.rows(self.MODULE) if str(row.get("检测编号")) == code),
            None,
        )

    def run_action(
        self, entry_id: int | str, action: str, payload: Any = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action in self.CORRECTION_ACTIONS:
            result, message = soil_handover_service.correct_sample(entry_id, payload)
            if result is None:
                return None, message
            return result.get("soil_entry") or result.get("correction"), result.get("message", message)
        if action in self.SIGN_ACTIONS:
            result, message = soil_handover_service.sign_correction(entry_id, payload)
            if result is None:
                return None, message
            return result.get("soil_entry") or result.get("correction"), result.get("message", message)
        return super().run_action(entry_id, action, payload)
