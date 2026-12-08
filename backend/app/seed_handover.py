"""土检交接场景的初始聚合数据。

交接单是“收拢办理依据”的核心：一份交接 CSV 对应一份交接单，冻结发班时的
样本结论摘要；更正、签收、领用回执和施肥方案的实际采用都挂在同一份交接单上。

初始世界状态（与任务场景一致）：
- 土检员赵养护把同根区 RZ-T2-E 的 S44、S45 做成一份交接 CSV，发给一班、二班；
- S44 的首笔用量已由一班签领，原回执 RC-S44-01 存档（含量仍为 2.7%）；
- S45 尚未签领，CSV 摘要保留初测有机质 1.6%（换班后实验室才更正，见领域服务）。
"""
from __future__ import annotations

from typing import Any

from app.seed import SEED_ROWS

# 交接 CSV 的旧表头：包含土壤检测原字段（检测编号/古树编号/有机质含量……），
# 并追加交接办理列。表头在交接单生成时冻结，之后更正不同步改写这份 CSV。
HANDOVER_CSV_HEADER: list[str] = [
    "交接编号",
    "根区编号",
    "样本编号",
    "检测编号",
    "古树编号",
    "有机质含量",
    "pH值",
    "速效氮",
    "速效磷",
    "检测人",
    "检测日期",
    "采样说明",
    "交接状态",
    "有效结论",
    "回执编号",
]

HANDOVER_ID = "HO-S44-S45"


def _soil_by_code() -> dict[str, dict[str, Any]]:
    return {
        str(row.get("检测编号")): row
        for row in SEED_ROWS["soil_test"]
        if str(row.get("检测编号")) in {"S44", "S45"}
    }


def _csv_row(
    handover_id: str,
    root_zone: str,
    code: str,
    soil: dict[str, Any],
    state_text: str,
    conclusion: str,
    receipt_no: str = "",
) -> list[Any]:
    """按冻结表头生成一行；采样说明中的换行由 csv 写入器加引号完整保留。"""
    return [
        handover_id,
        root_zone,
        code,
        soil.get("检测编号", ""),
        soil.get("古树编号", ""),
        soil.get("有机质含量", ""),
        soil.get("pH值", ""),
        soil.get("速效氮", ""),
        soil.get("速效磷", ""),
        soil.get("检测人", ""),
        soil.get("检测日期", ""),
        soil.get("采样说明", ""),
        state_text,
        conclusion,
        receipt_no,
    ]


def build_seed_handover_state() -> dict[str, Any]:
    soil = _soil_by_code()
    s44 = soil["S44"]
    s45 = soil["S45"]
    root_zone = str(s44.get("根区编号"))

    s44_receipt = {
        "receipt_id": "RC-S44-01",
        "handover_id": HANDOVER_ID,
        "handover_no": HANDOVER_ID,
        "sample_code": "S44",
        "soil_entry_id": s44["id"],
        "shift": "一班",
        "operator": "秦施肥",
        "applicant": "一班",
        "quantity": "40kg",
        "quantity_text": "40kg（首笔用量）",
        "status": "有效",
        "conclusion": str(s44.get("有机质含量")),
        "conclusion_snapshot": {
            "检测编号": s44.get("检测编号"),
            "古树编号": s44.get("古树编号"),
            "根区编号": root_zone,
            "有机质含量": s44.get("有机质含量"),
            "pH值": s44.get("pH值"),
            "速效氮": s44.get("速效氮"),
            "速效磷": s44.get("速效磷"),
            "检测人": s44.get("检测人"),
            "检测日期": s44.get("检测日期"),
        },
        "correction_id": None,
        "correction_version": 0,
        "stale_basis": None,
        "source": "交接签领",
        "via": "soil_handover",
        "plan_id": 4,
        "plan_code": "FERT-0004",
        "remark": "S44 首笔用量已经签领，原回执保存实际含量，后续不得按旧浓度核销",
        "created_at": "2026-12-06 14:20:00",
    }

    handover = {
        "id": HANDOVER_ID,
        "handover_no": HANDOVER_ID,
        "code": "JH-S44-S45",
        "title": "TREE-0002 同根区土样交接（S44、S45）",
        "tree_code": "TREE-0002",
        "root_zone": root_zone,
        "created_by": "赵养护",
        "created_at": "2026-12-06 09:30:00",
        "distributed_to": ["一班", "二班"],
        "shifts": ["一班", "二班"],
        "csv_header": list(HANDOVER_CSV_HEADER),
        "csv_filename": f"{HANDOVER_ID}.csv",
        "csv_synced": True,  # CSV 摘要与发班时结论一致；S45 更正后不再同步
        "samples": [
            {
                "sample_code": "S44",
                "soil_entry_id": s44["id"],
                "root_zone": root_zone,
                "frozen_conclusion": str(s44.get("有机质含量")),
                "current_conclusion": str(s44.get("有机质含量")),
                "snapshot": {
                    field: s44.get(field)
                    for field in (
                        "检测编号", "古树编号", "根区编号", "有机质含量", "pH值",
                        "速效氮", "速效磷", "检测人", "检测日期", "采样说明",
                    )
                },
                "csv_row": _csv_row(
                    HANDOVER_ID, root_zone, "S44", s44,
                    state_text="已签领", conclusion=str(s44.get("有机质含量")),
                    receipt_no="RC-S44-01",
                ),
                "state": "已领用",
                "receipt_ids": ["RC-S44-01"],
                "correction_ids": [],
                "correction": None,
            },
            {
                "sample_code": "S45",
                "soil_entry_id": s45["id"],
                "root_zone": root_zone,
                "frozen_conclusion": str(s45.get("有机质含量")),
                "current_conclusion": str(s45.get("有机质含量")),
                "snapshot": {
                    field: s45.get(field)
                    for field in (
                        "检测编号", "古树编号", "根区编号", "有机质含量", "pH值",
                        "速效氮", "速效磷", "检测人", "检测日期", "采样说明",
                    )
                },
                # 注意：这里冻结的是初测 1.6%，实验室更正后这份 CSV 也不重写。
                "csv_row": _csv_row(
                    HANDOVER_ID, root_zone, "S45", s45,
                    state_text="待签领", conclusion=str(s45.get("有机质含量")),
                ),
                "state": "待领用",
                "receipt_ids": [],
                "correction_ids": [],
                "correction": None,
            },
        ],
        "receipts": [s44_receipt],
        "corrections": [],
        "attempts": [],
        "events": [
            {
                "at": "2026-12-06 09:30:00",
                "type": "handover_created",
                "actor": "赵养护",
                "message": "土检员将同根区 S44、S45 做成一份交接 CSV，发给一班、二班",
            },
            {
                "at": "2026-12-06 14:20:00",
                "type": "receipt_signed",
                "actor": "一班/秦施肥",
                "message": "S44 首笔用量 40kg 签领，回执 RC-S44-01 存档，有机质含量 2.7%",
                "receipt_id": "RC-S44-01",
            },
        ],
    }

    return {"handovers": [handover]}
