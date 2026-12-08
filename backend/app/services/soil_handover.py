"""土检取样交接领域服务。

收拢“取样 → 交接 CSV → 更正签收 → 领用回执 → 施肥方案实际采用”的办理依据：

* 一份交接单（handover）聚合同根区的若干土样，生成时冻结 CSV 表头与结论摘要；
* 实验室更正有机质含量生成更正记录，土检员签收后更正才成为“有效结论”；
* 领用（签领）以交接单内样本为范围，同一未领用样本在写锁内只允许一个有效回执，
  两个班并发提交时只有一个成功；
* 施肥方案的“确认效果”动作保持原状态语义，携带交接范围时额外完成实际采用核对，
  回执快照使用当前有效结论，绝不按未同步的旧 CSV 浓度核销。
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime
from typing import Any

from app.seed_handover import HANDOVER_CSV_HEADER
from app.store import Store, store

COLLECTION = "soil_handover"
NOW_FMT = "%Y-%m-%d %H:%M:%S"

# 土壤检测原导出字段（与 SoilTestService.LIST_FIELDS 保持一致，用于回执结论快照）
SOIL_FIELDS = [
    "检测编号", "古树编号", "有机质含量", "pH值",
    "速效氮", "速效磷", "检测人", "检测日期",
]

_HANDOVER_KEYS = (
    "handover_id", "handover_no", "handover", "ho_id", "handover_code",
    "交接编号", "交接单", "交接ID", "交接号",
)
_SHIFT_KEYS = ("shift", "shift_name", "shift_code", "shifts", "班次", "班别", "班组")
_OPERATOR_KEYS = (
    "operator", "applicant", "receiver", "signer", "领用人", "签收人",
    "经办人", "操作人", "值班人",
)
_QUANTITY_KEYS = ("quantity", "usage", "amount", "quantity_text", "用量", "数量", "领用量", "首笔用量")
_SAMPLE_LIST_KEYS = (
    "samples", "sample_codes", "sample_ids", "items", "selections", "adoptions",
    "adopted_samples", "样本", "样本列表", "领用样本", "采用样本", "选取样本",
)
_SAMPLE_CODE_KEYS = ("sample_code", "sample", "code", "样本编号", "检测编号", "sample_no")
_SAMPLE_QTY_KEYS = ("quantity", "usage", "amount", "用量", "数量")
_SAMPLE_CONCLUSION_KEYS = ("conclusion", "有机质含量", "有效结论", "结论", "stated_conclusion")
_NEW_VALUE_KEYS = (
    "有机质含量", "organic_matter", "value", "new_value", "corrected_value",
    "content", "new_om", "新值", "更正后含量", "更正后有机质含量",
)
_REASON_KEYS = ("reason", "更正原因", "原因", "说明", "remark_text")
_CORRECTED_BY_KEYS = ("corrected_by", "lab", "laboratory", "实验室", "检测人", "提交人")
_SIGNER_KEYS = ("signed_by", "signer", "sign_off_by", "签收人", "土检员", "签收")
_CORRECTION_ID_KEYS = ("correction_id", "correction_no", "更正编号", "更正ID")
_PLAN_ID_KEYS = ("plan_id", "fertilizer_plan_id", "fertilizer_id", "施肥方案id", "施肥编号id")


def now_text() -> str:
    return datetime.now().strftime(NOW_FMT)


def _payload_dict(payload: Any) -> dict[str, Any]:
    """把 pydantic 动作模型 / dict / None 统一成宽松字典，并解析 remark 里的 JSON。"""
    if payload is None:
        return {}
    if isinstance(payload, dict):
        data = dict(payload)
    else:
        data: dict[str, Any] = {}
        model_fields = getattr(type(payload), "model_fields", {})
        for name in model_fields:
            value = getattr(payload, name, None)
            if value is not None:
                data[name] = value
        for key, value in (getattr(payload, "model_extra", None) or {}).items():
            if value is not None:
                data.setdefault(key, value)
    remark = data.get("remark")
    if isinstance(remark, str) and remark.strip().startswith("{"):
        try:
            parsed = json.loads(remark)
        except (json.JSONDecodeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            for key, value in parsed.items():
                data.setdefault(key, value)
    return {key: value for key, value in data.items() if value is not None}


def _first(data: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    lowered = {str(k).casefold(): v for k, v in data.items()}
    for key in keys:
        value = lowered.get(key.casefold())
        if value not in (None, ""):
            return value
    return None


def _as_code_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            if isinstance(item, dict):
                code = _first(item, _SAMPLE_CODE_KEYS)
                if code is not None:
                    out.append(str(code).strip())
            else:
                out.append(str(item).strip())
        return [code for code in out if code]
    text = str(value).strip()
    if not text:
        return []
    if any(sep in text for sep in (",", "、", "，", ";")):
        for sep in ("、", "，", ";"):
            text = text.replace(sep, ",")
        return [part.strip() for part in text.split(",") if part.strip()]
    return [text]


def extract_selections(data: dict[str, Any]) -> list[dict[str, Any]]:
    """从宽松请求体中提取 ``[{code, quantity, conclusion}]`` 样本选择。"""
    selections: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(code: Any, quantity: Any = None, conclusion: Any = None) -> None:
        code_text = str(code).strip() if code is not None else ""
        if not code_text or code_text in seen:
            return
        seen.add(code_text)
        selections.append({
            "code": code_text,
            "quantity": str(quantity).strip() if quantity not in (None, "") else None,
            "conclusion": str(conclusion).strip() if conclusion not in (None, "") else None,
        })

    for key in _SAMPLE_LIST_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    add(
                        _first(item, _SAMPLE_CODE_KEYS),
                        _first(item, _SAMPLE_QTY_KEYS),
                        _first(item, _SAMPLE_CONCLUSION_KEYS),
                    )
                else:
                    add(item)
        elif isinstance(value, str):
            for code in _as_code_list(value):
                add(code)

    single_code = _first(data, _SAMPLE_CODE_KEYS)
    if single_code is not None and not selections:
        add(
            single_code,
            _first(data, _QUANTITY_KEYS),
            _first(data, _SAMPLE_CONCLUSION_KEYS),
        )
    return selections


def payload_has_adoption(payload: Any) -> bool:
    """判断动作请求是否携带“按土检交接实际采用”的办理信息。"""
    data = _payload_dict(payload)
    if _first(data, _HANDOVER_KEYS) is not None:
        return True
    return bool(extract_selections(data))


def _sanitize_csv_value(value: Any) -> Any:
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


class SoilHandoverService:
    """土检交接聚合服务；所有写操作都在 ``soil_handover`` 集合的写锁事务内完成。"""

    # ---------------- 读取 ----------------

    def state(self) -> dict[str, Any]:
        doc = store.read_collection(COLLECTION)
        if isinstance(doc, dict) and isinstance(doc.get("handovers"), list):
            return doc
        return {"handovers": []}

    def list_handovers(
        self, tree_code: str | None = None, sample_code: str | None = None
    ) -> list[dict[str, Any]]:
        result = []
        for handover in self.state()["handovers"]:
            if tree_code and str(handover.get("tree_code")) != str(tree_code):
                continue
            if sample_code and not any(
                str(s.get("sample_code")) == str(sample_code)
                for s in handover.get("samples", [])
            ):
                continue
            result.append(self.public_handover(handover))
        return result

    def get_handover(self, hid: str | None) -> dict[str, Any] | None:
        if hid is None:
            return None
        target = str(hid).strip()
        for handover in self.state()["handovers"]:
            aliases = {
                str(handover.get("id", "")),
                str(handover.get("handover_no", "")),
                str(handover.get("code", "")),
            }
            if target in aliases:
                return handover
        for handover in self.state()["handovers"]:
            if any(str(s.get("sample_code")) == target for s in handover.get("samples", [])):
                return handover
        return None

    def public_handover(self, handover: dict[str, Any]) -> dict[str, Any]:
        """补充“剩余样本/已更正条目”视图，供重新接手时辨认。"""
        valid_receipt_codes = {
            str(r.get("sample_code"))
            for r in handover.get("receipts", [])
            if r.get("status") == "有效"
        }
        remaining = [
            {
                "sample_code": s.get("sample_code"),
                "soil_entry_id": s.get("soil_entry_id"),
                "tree_code": handover.get("tree_code"),
                "root_zone": s.get("root_zone") or handover.get("root_zone"),
                "frozen_conclusion": s.get("frozen_conclusion"),
                "current_conclusion": s.get("current_conclusion"),
                "state": s.get("state"),
                "correction_id": (s.get("correction") or {}).get("correction_id"),
                "correction_signed": (s.get("correction") or {}).get("sign_status") == "已签收",
            }
            for s in handover.get("samples", [])
            if str(s.get("sample_code")) not in valid_receipt_codes
        ]
        corrected = [
            {
                "sample_code": c.get("sample_code"),
                "correction_id": c.get("correction_id"),
                "old_value": c.get("old_value"),
                "new_value": c.get("new_value"),
                "sign_status": c.get("sign_status"),
                "signed_by": c.get("signed_by"),
                "signed_at": c.get("signed_at"),
                "created_at": c.get("created_at"),
            }
            for c in handover.get("corrections", [])
        ]
        view = dict(handover)
        view["ok"] = True
        view["remaining_samples"] = remaining
        view["remaining_count"] = len(remaining)
        view["corrected_entries"] = corrected
        view["adopted_sample_codes"] = sorted(valid_receipt_codes)
        return view

    def list_receipts(self, hid: str) -> list[dict[str, Any]]:
        handover = self.get_handover(hid)
        return list(handover["receipts"]) if handover else []

    def list_corrections(self) -> list[dict[str, Any]]:
        corrections: list[dict[str, Any]] = []
        for handover in self.state()["handovers"]:
            corrections.extend(handover.get("corrections", []))
        return corrections

    def render_csv(self, handover: dict[str, Any]) -> tuple[str, str]:
        """按交接单冻结的旧表头渲染 CSV；换行单元格由 csv 模块引号完整保留。"""
        output = io.StringIO()
        output.write("﻿")  # 与日常导出一致的 BOM，Excel 打开不乱码
        writer = csv.writer(output, lineterminator="\n")
        header = handover.get("csv_header") or list(HANDOVER_CSV_HEADER)
        writer.writerow(header)
        rows = handover.get("csv_rows")
        if rows is None:
            rows = [s.get("csv_row") for s in handover.get("samples", []) if s.get("csv_row")]
        for row in rows:
            writer.writerow([_sanitize_csv_value(value) for value in row])
        filename = str(handover.get("csv_filename") or f"{handover.get('id', 'handover')}.csv")
        return output.getvalue(), filename

    # ---------------- 创建交接单 ----------------

    def create_handover(self, payload: Any) -> tuple[dict[str, Any] | None, str]:
        data = _payload_dict(payload)
        selections = extract_selections(data)
        codes = [item["code"] for item in selections]
        if not codes:
            codes = _as_code_list(_first(data, _SAMPLE_LIST_KEYS) or data.get("sample_codes"))
        if not codes:
            return None, "缺少交接样本：请提供 sample_codes / samples（如 S44、S45）"

        requested_id = _first(data, _HANDOVER_KEYS)
        created_by = str(
            _first(data, ("created_by", "土检员", "制作人", "检测人", "operator")) or "赵养护"
        )

        with store.edit_collection(COLLECTION, default={"handovers": []}) as (db, state):
            soil_rows = Store.read(db, "soil_test")
            soil_by_code = {str(r.get("检测编号")): r for r in soil_rows}
            soil_by_id = {int(r.get("id", 0)): r for r in soil_rows if isinstance(r.get("id"), int)}

            resolved: list[tuple[str, dict[str, Any]]] = []
            for code in codes:
                soil = soil_by_code.get(code)
                if soil is None and code.isdigit():
                    soil = soil_by_id.get(int(code))
                    if soil is not None:
                        code = str(soil.get("检测编号"))
                if soil is None:
                    return None, f"样本 {code} 不存在于土壤检测登记，无法纳入交接范围"
                resolved.append((code, soil))

            root_keys = {
                str(row.get("根区编号") or row.get("古树编号") or "") for _, row in resolved
            }
            if len(root_keys) > 1:
                return None, "所选样本不属于同一根区，不能做成同一份土检交接 CSV"
            root_zone = str(resolved[0][1].get("根区编号") or resolved[0][1].get("古树编号"))
            tree_code = str(resolved[0][1].get("古树编号") or "")

            # 幂等：同一组样本已有交接单时返回原单（重复发班/重试不制造第二份范围）。
            sample_set = {code for code, _ in resolved}
            for existing in state["handovers"]:
                existing_codes = {str(s.get("sample_code")) for s in existing.get("samples", [])}
                if existing_codes == sample_set:
                    return self.public_handover(existing), (
                        f"交接单 {existing['id']} 已存在，返回原交接范围与回执"
                    )
            if requested_id:
                for existing in state["handovers"]:
                    if str(existing.get("id")) == str(requested_id):
                        return self.public_handover(existing), f"交接单 {requested_id} 已存在"

            hid = (
                str(requested_id)
                if requested_id
                else f"HO-{datetime.now():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}"
            )
            header = list(HANDOVER_CSV_HEADER)
            samples_doc: list[dict[str, Any]] = []
            csv_rows: list[list[Any]] = []
            for code, soil in resolved:
                snapshot = {field: soil.get(field) for field in SOIL_FIELDS + ["根区编号", "采样说明"]}
                csv_row = [
                    hid, root_zone, code,
                    soil.get("检测编号", ""), soil.get("古树编号", ""),
                    soil.get("有机质含量", ""), soil.get("pH值", ""),
                    soil.get("速效氮", ""), soil.get("速效磷", ""),
                    soil.get("检测人", ""), soil.get("检测日期", ""),
                    soil.get("采样说明", ""), "待签领", soil.get("有机质含量", ""), "",
                ]
                csv_rows.append(csv_row)
                samples_doc.append({
                    "sample_code": code,
                    "soil_entry_id": soil.get("id"),
                    "root_zone": root_zone,
                    "frozen_conclusion": str(soil.get("有机质含量", "")),
                    "current_conclusion": str(soil.get("有机质含量", "")),
                    "snapshot": snapshot,
                    "csv_row": csv_row,
                    "state": "待领用",
                    "receipt_ids": [],
                    "correction_ids": [],
                    "correction": None,
                })

            shifts = _first(data, ("shifts", "distributed_to", "发放班次"))
            if isinstance(shifts, str):
                shifts = _as_code_list(shifts)
            shifts = list(shifts) if shifts else ["一班", "二班"]
            handover = {
                "id": hid,
                "handover_no": hid,
                "code": str(data.get("code") or f"JH-{hid}"),
                "title": str(data.get("title") or f"{tree_code} 同根区土样交接（{'、'.join(codes)}）"),
                "tree_code": tree_code,
                "root_zone": root_zone,
                "created_by": created_by,
                "created_at": now_text(),
                "distributed_to": shifts,
                "shifts": shifts,
                "csv_header": header,
                "csv_rows": csv_rows,
                "csv_filename": f"{hid}.csv",
                "csv_synced": True,
                "samples": samples_doc,
                "receipts": [],
                "corrections": [],
                "attempts": [],
                "events": [{
                    "at": now_text(), "type": "handover_created", "actor": created_by,
                    "message": f"土检员将同根区 {'、'.join(codes)} 做成一份交接 CSV，发给 {'、'.join(map(str, shifts))}",
                }],
            }
            state["handovers"].append(handover)
            return self.public_handover(handover), f"交接 CSV 已生成：{hid}（样本 {'、'.join(codes)}）"

    # ---------------- 更正与签收 ----------------

    def correct_sample(self, entry_ref: Any, payload: Any) -> tuple[dict[str, Any] | None, str]:
        data = _payload_dict(payload)
        new_value = _first(data, _NEW_VALUE_KEYS)
        if new_value is None:
            return None, "缺少更正后的有机质含量（如 有机质含量=2.4%）"
        new_value = str(new_value).strip()
        reason = str(_first(data, _REASON_KEYS) or "实验室复核更正")
        corrected_by = str(_first(data, _CORRECTED_BY_KEYS) or "实验室")

        with store.edit_collection(COLLECTION, default={"handovers": []}) as (db, state):
            soil_rows = Store.read(db, "soil_test")
            ref = str(entry_ref if entry_ref is not None else data.get("entry_id") or "").strip()
            soil = None
            code = None
            if ref.isdigit():
                soil = next((r for r in soil_rows if int(r.get("id", -1)) == int(ref)), None)
                if soil is not None:
                    code = str(soil.get("检测编号"))
            if soil is None:
                code = str(_first(data, _SAMPLE_CODE_KEYS) or ref)
                soil = next((r for r in soil_rows if str(r.get("检测编号")) == code), None)
            if soil is None or not code:
                return None, f"土壤检测样本 {entry_ref} 不存在"

            old_value = str(soil.get("有机质含量", ""))
            handover = next(
                (h for h in state["handovers"]
                 if any(str(s.get("sample_code")) == code for s in h.get("samples", []))),
                None,
            )

            seq = sum(
                1 for h in state["handovers"] for c in h.get("corrections", [])
                if c.get("sample_code") == code
            ) + 1
            cid = f"COR-{code}-{seq:02d}"
            correction = {
                "correction_id": cid,
                "更正编号": cid,
                "handover_id": handover["id"] if handover else None,
                "sample_code": code,
                "样本编号": code,
                "soil_entry_id": soil.get("id"),
                "field": "有机质含量",
                "字段": "有机质含量",
                "old_value": old_value,
                "旧含量": old_value,
                "new_value": new_value,
                "新含量": new_value,
                "reason": reason,
                "更正原因": reason,
                "corrected_by": corrected_by,
                "更正人": corrected_by,
                "status": "待签收",
                "sign_status": "待签收",
                "created_at": now_text(),
                "signed_by": None,
                "signed_at": None,
                "sign_remark": None,
            }

            # 原登记更新为实验室更正后的含量，并保留更正轨迹（同一事务回写 modules 表）
            soil["有机质含量"] = new_value
            soil.setdefault("更正记录", []).append({
                "correction_id": cid, "字段": "有机质含量",
                "old_value": old_value, "new_value": new_value,
                "reason": reason, "corrected_by": corrected_by,
                "created_at": correction["created_at"], "sign_status": "待签收",
            })
            Store.write_module(db, "soil_test", soil_rows)

            if handover is not None:
                handover.setdefault("corrections", []).append(correction)
                sample = next(s for s in handover["samples"] if str(s.get("sample_code")) == code)
                sample.setdefault("correction_ids", []).append(cid)
                sample["correction"] = dict(correction)
                sample["current_conclusion"] = new_value
                if sample.get("state") != "已领用":
                    sample["state"] = "更正待签收"
                # 冻结的 csv_row / frozen_conclusion 刻意不改：CSV 交接摘要仍未同步。
                handover["csv_synced"] = False
                handover.setdefault("events", []).append({
                    "at": correction["created_at"], "type": "correction_submitted",
                    "actor": corrected_by,
                    "message": (
                        f"实验室更正 {code} 有机质含量：{old_value} → {new_value}"
                        f"（{cid}，待土检签收）；交接 CSV 摘要保持旧值"
                    ),
                    "correction_id": cid,
                })
            else:
                state.setdefault("corrections", []).append(correction)

            message = f"已登记 {code} 有机质更正 {old_value} → {new_value}（{cid}），等待土检员签收"
            payload = {
                "ok": True,
                "message": message,
                "correction": correction,
                "soil_entry": soil,
                "handover_id": handover["id"] if handover else None,
            }
            return payload, message

    def sign_correction(self, ref: Any, payload: Any = None) -> tuple[dict[str, Any] | None, str]:
        data = _payload_dict(payload)
        cid = _first(data, _CORRECTION_ID_KEYS) or (str(ref) if ref is not None else None)
        signer = str(_first(data, _SIGNER_KEYS) or "赵养护（土检员）")
        remark = str(data.get("sign_remark") or data.get("remark") or "土检侧正式签收更正")

        with store.edit_collection(COLLECTION, default={"handovers": []}) as (db, state):
            all_corrections: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
            for handover in state["handovers"]:
                for correction in handover.get("corrections", []):
                    all_corrections.append((correction, handover))
            for correction in state.get("corrections", []):
                all_corrections.append((correction, None))

            target = None
            if cid:
                target = next(
                    (c for c, _ in all_corrections if c.get("correction_id") == str(cid)), None
                )
            if target is None and ref is not None:
                ref_text = str(ref).strip()
                soil_rows = Store.read(db, "soil_test")
                code = None
                if ref_text.isdigit():
                    soil = next((r for r in soil_rows if int(r.get("id", -1)) == int(ref_text)), None)
                    code = str(soil.get("检测编号")) if soil else None
                else:
                    code = ref_text
                if code:
                    for correction, _ in reversed(all_corrections):
                        if correction.get("sample_code") == code:
                            target = correction
                            break
            if target is None:
                return None, f"未找到待签收的有机质更正（{cid or ref}）"

            if target.get("sign_status") == "已签收":
                message = (
                    f"更正 {target['correction_id']} 已于 {target.get('signed_at')} "
                    f"由 {target.get('signed_by')} 签收"
                )
                return {"ok": True, "message": message, "correction": target, "already_signed": True}, message

            signed_at = now_text()
            target["status"] = "已签收"
            target["sign_status"] = "已签收"
            target["signed_by"] = signer
            target["signed_at"] = signed_at
            target["sign_remark"] = remark

            code = target.get("sample_code")
            soil_rows = Store.read(db, "soil_test")
            soil = next((r for r in soil_rows if str(r.get("检测编号")) == str(code)), None)
            if soil is not None:
                for record in soil.get("更正记录", []):
                    if record.get("correction_id") == target["correction_id"]:
                        record["sign_status"] = "已签收"
                        record["signed_by"] = signer
                        record["signed_at"] = signed_at
                Store.write_module(db, "soil_test", soil_rows)

            for handover in state["handovers"]:
                if handover.get("id") == target.get("handover_id"):
                    for sample in handover.get("samples", []):
                        if str(sample.get("sample_code")) == str(code):
                            if sample.get("correction", {}).get("correction_id") == target["correction_id"]:
                                sample["correction"] = dict(target)
                            if sample.get("state") == "更正待签收":
                                sample["state"] = "更正已签收"
                    handover.setdefault("events", []).append({
                        "at": signed_at, "type": "correction_signed", "actor": signer,
                        "message": (
                            f"土检侧正式签收 {code} 有机质更正 {target['correction_id']}："
                            f"有效结论 {target.get('new_value')}；CSV 交接摘要仍未同步"
                        ),
                        "correction_id": target["correction_id"],
                    })

            message = f"已签收 {code} 有机质更正 {target['correction_id']}，有效结论为 {target.get('new_value')}"
            return {
                "ok": True,
                "message": message,
                "correction": target,
                "soil_entry": soil,
            }, message

    # ---------------- 领用回执（并发安全的核心） ----------------

    def submit_claim(self, hid: str | None, payload: Any) -> tuple[dict[str, Any] | None, str]:
        data = _payload_dict(payload)
        handover_ref = hid or _first(data, _HANDOVER_KEYS)
        plan_id = _first(data, _PLAN_ID_KEYS)
        try:
            plan_id = int(plan_id) if plan_id not in (None, "") else None
        except (TypeError, ValueError):
            plan_id = None
        return self._process_claim(handover_ref, data, plan_id=plan_id)

    def adopt_via_plan(
        self, plan_id: int, payload: Any
    ) -> tuple[dict[str, Any] | None, str]:
        """施肥方案办理实际采用的完整结果（含回执与施肥记录）。"""
        data = _payload_dict(payload)
        result, message = self._process_claim(
            _first(data, _HANDOVER_KEYS), data, plan_id=int(plan_id)
        )
        if result is None:
            return None, message
        fert = result.get("fert")
        if fert is not None:
            try:
                from app.services.cross_module import orchestrator
                orchestrator.on_status_change("fertilizer_plan", fert, "效果良好")
            except Exception:  # noqa: BLE001 - 联动失败不应回滚已落库的领用
                pass
        return result, message

    def confirm_effect_adoption(
        self, plan_id: int, payload: Any
    ) -> tuple[dict[str, Any] | None, str]:
        """施肥方案“确认效果”携带交接范围时的实际采用办理。

        保持原动作意义：施肥记录状态仍流转到“效果良好”；额外完成交接范围核对、
        样本有效结论标记与合规领用回执（每样本至多一个有效回执）。
        """
        result, message = self.adopt_via_plan(plan_id, payload)
        if result is None:
            return None, message
        return result.get("fert"), message

    def _process_claim(
        self, handover_ref: Any, data: dict[str, Any], *, plan_id: int | None
    ) -> tuple[dict[str, Any] | None, str]:
        selections = extract_selections(data)
        if not selections:
            return None, "未指定实际采用的交接样本（samples/sample_code，如 S45）"
        shift = _first(data, _SHIFT_KEYS)
        shift_text = str(shift).strip() if shift else "未分班"
        operator = _first(data, _OPERATOR_KEYS) or shift_text
        operator_text = str(operator).strip()
        request_quantity = _first(data, _QUANTITY_KEYS)

        with store.edit_collection(COLLECTION, default={"handovers": []}) as (db, state):
            handover = None
            if handover_ref:
                ref = str(handover_ref).strip()
                handover = next(
                    (
                        h for h in state["handovers"]
                        if ref in {str(h.get("id")), str(h.get("handover_no")), str(h.get("code"))}
                    ),
                    None,
                )
            if handover is None:
                # 未给交接号时，按样本集合反查唯一交接单
                codes = {s["code"] for s in selections}
                candidates = [
                    h for h in state["handovers"]
                    if codes & {str(s.get("sample_code")) for s in h.get("samples", [])}
                ]
                if len(candidates) == 1:
                    handover = candidates[0]
            if handover is None:
                return None, (
                    f"核对土检交接范围失败：找不到交接单 {handover_ref or '（未指定）'}，"
                    "请先取交接 CSV/交接单"
                )

            soil_rows = Store.read(db, "soil_test")
            soil_by_code = {str(r.get("检测编号")): r for r in soil_rows}
            fert_rows = Store.read(db, "fertilizer_plan") if plan_id is not None else None
            fert = next(
                (r for r in (fert_rows or []) if int(r.get("id", -1)) == plan_id), None
            )
            if plan_id is not None and fert is None:
                return None, f"施肥方案 {plan_id} 不存在，无法登记实际采用"

            samples_by_code = {str(s.get("sample_code")): s for s in handover.get("samples", [])}
            scope_codes = set(samples_by_code)

            # 1) 范围核对：申请样本必须在这份交接范围内
            out_of_scope = [s["code"] for s in selections if s["code"] not in scope_codes]
            if out_of_scope:
                return None, (
                    f"样本 {'、'.join(out_of_scope)} 不在交接单 {handover['id']} 的土检交接范围内"
                    f"（范围：{'、'.join(sorted(scope_codes))}），不能按该交接办理实际采用"
                )

            # 2) 并发/重复领用核对：已有有效回执的样本不能再次发出有效领用结果
            valid_receipts = [
                r for r in handover.get("receipts", []) if r.get("status") == "有效"
            ]
            claimed_codes = {str(r.get("sample_code")) for r in valid_receipts}
            conflicts = []
            for sel in selections:
                code = sel["code"]
                if code in claimed_codes or samples_by_code[code].get("state") == "已领用":
                    prior = next(
                        (r for r in valid_receipts if str(r.get("sample_code")) == code), None
                    )
                    conflicts.append({
                        "code": code,
                        "receipt_id": (prior or {}).get("receipt_id"),
                        "shift": (prior or {}).get("shift"),
                        "created_at": (prior or {}).get("created_at"),
                    })
            if conflicts:
                detail = "；".join(
                    f"{c['code']} 已有有效回执 {c['receipt_id']}（{c['shift']}，{c['created_at']}）"
                    for c in conflicts
                )
                attempt = {
                    "at": now_text(), "type": "claim_conflict", "shift": shift_text,
                    "operator": operator_text,
                    "codes": [s["code"] for s in selections],
                    "result": "冲突未生效",
                    "message": f"领用冲突：{detail}；同一交接剩余样本只能发出一个有效领用结果",
                }
                handover.setdefault("attempts", []).append(attempt)
                handover.setdefault("events", []).append({
                    "at": attempt["at"], "type": "claim_conflict", "actor": operator_text,
                    "message": attempt["message"],
                })
                return None, (
                    f"领用冲突：{detail}。两班选择同一份交接的剩余样本时，现场只能发出一个有效领用结果；"
                    "请土检员按原回执辨认尚未采用的具体样本"
                )

            # 3) 全部通过后，在同一写事务内一次性创建回执（并发请求在此串行）
            created: list[dict[str, Any]] = []
            adoption_marks: list[dict[str, Any]] = []
            for sel in selections:
                code = sel["code"]
                sample_doc = samples_by_code[code]
                soil = soil_by_code.get(code) or next(
                    (r for r in soil_rows if r.get("id") == sample_doc.get("soil_entry_id")),
                    None,
                )
                current_conclusion = (
                    str(soil.get("有机质含量", ""))
                    if soil else sample_doc.get("current_conclusion", "")
                )

                signed_correction = None
                for correction in reversed(handover.get("corrections", [])):
                    if (
                        correction.get("sample_code") == code
                        and correction.get("sign_status") == "已签收"
                    ):
                        signed_correction = correction
                        break
                stated = sel.get("conclusion") or (
                    str(data["有机质含量"]) if data.get("有机质含量") else None
                )
                stale_basis = None
                if stated and str(stated).strip() != current_conclusion:
                    stale_basis = str(stated).strip()

                seq = len(handover.get("receipts", [])) + 1
                receipt_id = (
                    f"RC-{datetime.now():%Y%m%d%H%M%S}-{seq:03d}-{uuid.uuid4().hex[:4]}"
                )
                quantity_text = sel.get("quantity") or (
                    str(request_quantity) if request_quantity else "按交接余量"
                )
                receipt = {
                    "receipt_id": receipt_id,
                    "回执编号": receipt_id,
                    "handover_id": handover["id"],
                    "handover_no": handover.get("handover_no", handover["id"]),
                    "交接编号": handover["id"],
                    "sample_code": code,
                    "样本编号": code,
                    "soil_entry_id": sample_doc.get("soil_entry_id"),
                    "shift": shift_text,
                    "班次": shift_text,
                    "operator": operator_text,
                    "领用人": operator_text,
                    "applicant": operator_text,
                    "quantity": quantity_text,
                    "用量": quantity_text,
                    "quantity_text": quantity_text,
                    "status": "有效",
                    "状态": "有效",
                    "conclusion": current_conclusion,
                    "有效结论": current_conclusion,
                    "conclusion_snapshot": {
                        field: (soil or {}).get(field) for field in SOIL_FIELDS
                    },
                    "correction_id": signed_correction["correction_id"] if signed_correction else None,
                    "更正编号": signed_correction["correction_id"] if signed_correction else None,
                    "correction_version": 1 if signed_correction else 0,
                    "correction_old_value": (
                        signed_correction.get("old_value") if signed_correction else None
                    ),
                    "stale_basis": stale_basis,
                    "旧浓度依据": stale_basis,
                    "source": "施肥方案确认效果" if plan_id is not None else "交接领用",
                    "办理依据": f"交接单 {handover['id']} / 样本 {code}",
                    "plan_id": plan_id,
                    "plan_code": fert.get("施肥编号") if fert else None,
                    "created_at": now_text(),
                    "签收时间": now_text(),
                    "remark": (
                        f"按更正签收后的有效结论 {current_conclusion} 办理，"
                        f"未按旧浓度 {stale_basis} 核销"
                        if stale_basis
                        else f"按交接范围实际采用 {code}，有效结论 {current_conclusion}"
                    ),
                }
                handover["receipts"].append(receipt)
                sample_doc.setdefault("receipt_ids", []).append(receipt_id)
                sample_doc["state"] = "已领用"
                sample_doc["last_receipt_id"] = receipt_id
                sample_doc["current_conclusion"] = current_conclusion
                created.append(receipt)

                if soil is not None:
                    soil.setdefault("领用记录", []).append({
                        "回执编号": receipt_id,
                        "交接编号": handover["id"],
                        "班次": shift_text,
                        "领用人": operator_text,
                        "用量": quantity_text,
                        "结论依据": current_conclusion,
                        "更正编号": receipt["correction_id"],
                        "状态": "有效",
                        "签收时间": receipt["created_at"],
                    })

                adoption_marks.append({
                    "sample_code": code,
                    "样本编号": code,
                    "conclusion": current_conclusion,
                    "有效结论": current_conclusion,
                    "receipt_id": receipt_id,
                    "回执编号": receipt_id,
                    "shift": shift_text,
                    "班次": shift_text,
                    "quantity": quantity_text,
                    "correction_id": receipt["correction_id"],
                    "stale_basis": stale_basis,
                    "adopted_at": receipt["created_at"],
                })

            # 4) 回写原登记（S44 含量与领用记录保持一致；S45 联动领用记录）
            Store.write_module(db, "soil_test", soil_rows)

            # 5) 施肥方案：保持“确认效果”原意义（→效果良好），并标记实际采用范围
            fert_view = None
            if fert is not None:
                fert["status"] = "效果良好"
                fert["pending"] = True
                fert["abnormal"] = False
                fert["土检交接编号"] = handover["id"]
                adopted = fert.setdefault("采用样本", [])
                adopted_en = fert.setdefault("adopted_samples", [])
                for mark in adoption_marks:
                    if not any(m.get("receipt_id") == mark["receipt_id"] for m in adopted):
                        adopted.append(mark)
                        adopted_en.append(mark)
                fert["本次领用回执"] = [r["receipt_id"] for r in created]
                fert["最近核对交接"] = handover["id"]
                Store.write_module(db, "fertilizer_plan", fert_rows)
                fert_view = fert

            handover.setdefault("events", []).append({
                "at": now_text(), "type": "claim_issued", "actor": operator_text,
                "message": (
                    f"{shift_text} 按交接 {handover['id']} 实际领用 "
                    f"{'、'.join(r['sample_code'] for r in created)}，"
                    f"有效回执 {'、'.join(r['receipt_id'] for r in created)}；"
                    + (
                        "按更正后结论办理，未按旧浓度核销"
                        if any(r["stale_basis"] for r in created)
                        else "结论与登记一致"
                    )
                ),
                "receipt_ids": [r["receipt_id"] for r in created],
            })

        codes_text = "、".join(r["sample_code"] for r in created)
        receipt_text = "、".join(r["receipt_id"] for r in created)
        corrected_note = ""
        corrected_receipt = next((r for r in created if r["correction_id"]), None)
        if corrected_receipt is not None:
            corrected_note = (
                f"；{corrected_receipt['sample_code']} 采用已签收更正 "
                f"{corrected_receipt['correction_id']} 的有效结论 "
                f"{corrected_receipt['conclusion']}"
                + (
                    f"（请求所持旧浓度 {corrected_receipt['stale_basis']} 未用于核销）"
                    if corrected_receipt["stale_basis"]
                    else ""
                )
            )
        message = (
            f"确认效果已按土检交接 {handover['id']} 核对办理：实际采用 {codes_text}，"
            f"发出有效领用回执 {receipt_text}（班次 {shift_text}）{corrected_note}。"
            "同交接已领用样本（如 S44）的原回执与含量保持不变。"
        )
        result = {
            "ok": True,
            "message": message,
            "receipts": created,
            "receipt": created[0] if len(created) == 1 else None,
            "handover": self.public_handover(handover),
            "fert": fert_view,
        }
        return result, message


soil_handover_service = SoilHandoverService()
