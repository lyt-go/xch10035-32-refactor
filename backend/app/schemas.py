"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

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
    # 允许土检交接/实际采用等扩展字段（中文键或自定义键），旧动作只发 action 时行为不变。
    model_config = ConfigDict(extra="allow")

    action: str
    remark: str | None = None
    # 土检交接范围与实际采用（可选；缺省时动作保持模块原有语义）
    handover_id: str | None = None
    handover_no: str | None = None
    sample_code: str | None = None
    sample_codes: list[str] | None = None
    samples: list[dict[str, Any]] | None = None
    shift: str | None = None
    shift_name: str | None = None
    operator: str | None = None
    applicant: str | None = None
    quantity: str | None = None
    usage: str | None = None
    correction_id: str | None = None
    有机质含量: str | None = None
    班次: str | None = None
    交接编号: str | None = None
