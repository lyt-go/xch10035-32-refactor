"""土检取样交接接口：交接单/交接 CSV、更正签收、领用回执与实际采用。

路径同时提供业务语义路径（/api/soil-handovers/...）和贴齐现有模块的
（/api/soil_test/handovers/...）两组别名，请求体字段在领域服务中宽松兼容。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.services.soil_handover import soil_handover_service

router = APIRouter(prefix="/api", tags=["土检交接"])


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def _business_failure(message: str) -> dict[str, Any]:
    # 与统一动作接口一致：业务校验失败返回 200 + ok=false，HTTP 层只对资源不存在给 404。
    return {"ok": False, "message": message}


# ---------------- 交接单列表 / 创建 ----------------

@router.get("/soil_test/handovers")
@router.get("/soil-handovers")
@router.get("/soil_handovers")
@router.get("/handovers")
def list_handovers(
    tree_code: str | None = Query(default=None),
    sample_code: str | None = Query(default=None),
) -> dict[str, Any]:
    items = soil_handover_service.list_handovers(tree_code=tree_code, sample_code=sample_code)
    return {"ok": True, "items": items, "handovers": items, "total": len(items)}


@router.post("/soil_test/handovers")
@router.post("/soil-handovers")
@router.post("/soil_handovers")
@router.post("/handovers")
async def create_handover(request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    handover, message = soil_handover_service.create_handover(body)
    if handover is None:
        return _business_failure(message)
    return {"ok": True, "message": message, "handover": handover}


# ---------------- 更正记录查询 ----------------

@router.get("/soil_test/corrections")
@router.get("/soil-corrections")
def list_corrections() -> dict[str, Any]:
    items = soil_handover_service.list_corrections()
    return {"ok": True, "items": items, "corrections": items, "total": len(items)}


# ---------------- 交接单详情 / CSV / 回执 ----------------

@router.get("/soil_test/handovers/{hid}")
@router.get("/soil-handovers/{hid}")
@router.get("/soil_handovers/{hid}")
@router.get("/handovers/{hid}")
def get_handover(hid: str) -> dict[str, Any]:
    handover = soil_handover_service.get_handover(hid)
    if handover is None:
        raise HTTPException(status_code=404, detail=f"土检交接单 {hid} 不存在")
    return soil_handover_service.public_handover(handover)


@router.get("/soil_test/handovers/{hid}/csv")
@router.get("/soil_test/handovers/{hid}/export")
@router.get("/soil-handovers/{hid}/csv")
@router.get("/soil-handovers/{hid}/export")
@router.get("/soil_handovers/{hid}/csv")
def handover_csv(hid: str) -> StreamingResponse:
    handover = soil_handover_service.get_handover(hid)
    if handover is None:
        raise HTTPException(status_code=404, detail=f"土检交接单 {hid} 不存在")
    content, filename = soil_handover_service.render_csv(handover)
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/soil_test/handovers/{hid}/receipts")
@router.get("/soil-handovers/{hid}/receipts")
@router.get("/soil_handovers/{hid}/receipts")
def handover_receipts(hid: str) -> dict[str, Any]:
    handover = soil_handover_service.get_handover(hid)
    if handover is None:
        raise HTTPException(status_code=404, detail=f"土检交接单 {hid} 不存在")
    receipts = soil_handover_service.list_receipts(hid)
    return {
        "ok": True,
        "handover_id": handover.get("id"),
        "items": receipts,
        "receipts": receipts,
        "total": len(receipts),
    }


# ---------------- 领用提交（两班并发，只有一个有效结果） ----------------

@router.post("/soil_test/handovers/claim")
@router.post("/soil-handovers/claim")
@router.post("/soil_handovers/claim")
async def claim_handover_by_body(request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    hid = body.get("handover_id") or body.get("handover_no") or body.get("交接编号")
    result, message = soil_handover_service.submit_claim(str(hid) if hid else None, body)
    if result is None:
        return _business_failure(message)
    return result


@router.post("/soil_test/handovers/{hid}/claim")
@router.post("/soil_test/handovers/{hid}/领用")
@router.post("/soil-handovers/{hid}/claim")
@router.post("/soil-handovers/{hid}/requisition")
@router.post("/soil-handovers/{hid}/receive")
@router.post("/soil_handovers/{hid}/claim")
async def claim_handover(hid: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    result, message = soil_handover_service.submit_claim(hid, body)
    if result is None:
        return _business_failure(message)
    return result


# ---------------- 施肥方案侧的实际采用（确认效果的显式办理入口） ----------------

@router.post("/fertilizer_plan/{plan_id}/adopt")
@router.post("/fertilizer_plan/{plan_id}/claim")
@router.post("/fertilizer-plan/{plan_id}/adopt")
async def adopt_via_fertilizer_plan(plan_id: int, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    result, message = soil_handover_service.adopt_via_plan(plan_id, body)
    if result is None:
        return _business_failure(message)
    return {
        "ok": True,
        "message": message,
        "entry": result.get("fert"),
        "receipt": result.get("receipt"),
        "receipts": result.get("receipts"),
        "handover": result.get("handover"),
    }


# ---------------- 有机质更正（实验室提交 / 土检签收） ----------------

@router.post("/soil_test/corrections")
@router.post("/soil-corrections")
async def create_correction_by_body(request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    ref = body.get("entry_id") or body.get("soil_entry_id") or body.get("sample_code") or body.get("检测编号")
    result, message = soil_handover_service.correct_sample(ref, body)
    if result is None:
        return _business_failure(message)
    return result


@router.post("/soil_test/{entry_id}/correction")
@router.post("/soil_test/{entry_id}/corrections")
async def create_correction(entry_id: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    result, message = soil_handover_service.correct_sample(entry_id, body)
    if result is None:
        return _business_failure(message)
    return result


@router.post("/soil_test/corrections/{cid}/sign")
@router.post("/soil-corrections/{cid}/sign")
@router.post("/soil-handovers/corrections/{cid}/sign")
async def sign_correction(cid: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    body.setdefault("correction_id", cid)
    result, message = soil_handover_service.sign_correction(cid, body)
    if result is None:
        return _business_failure(message)
    return result


@router.post("/soil_test/{entry_id}/correction/{cid}/sign")
async def sign_correction_by_entry_and_cid(entry_id: str, cid: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    body.setdefault("correction_id", cid)
    result, message = soil_handover_service.sign_correction(cid, body)
    if result is None:
        return _business_failure(message)
    return result


@router.post("/soil_test/{entry_id}/sign-correction")
async def sign_correction_by_entry(entry_id: str, request: Request) -> dict[str, Any]:
    body = await _json_body(request)
    result, message = soil_handover_service.sign_correction(entry_id, body)
    if result is None:
        return _business_failure(message)
    return result
