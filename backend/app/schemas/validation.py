"""Schemas for /admin/validation: server-side report on the whole graph (never blocks saving)."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

Severity = Literal["error", "warning", "info"]


class ValidationIssueOut(BaseModel):
    code: str
    severity: Severity
    message: str
    hint: Optional[str] = None
    structure_id: Optional[int] = None
    structure_name: Optional[str] = None
    building_name: Optional[str] = None
    plan_id: Optional[int] = None
    floor_id: Optional[int] = None
    floor_name: Optional[str] = None
    node_ids: list[int] = []
    object_ids: list[int] = []
    # Точка фокуса на плане, пиксели
    x: Optional[float] = None
    y: Optional[float] = None


class ValidationSummaryOut(BaseModel):
    error: int = 0
    warning: int = 0
    info: int = 0


class ValidationReportOut(BaseModel):
    generated_at: datetime
    summary: ValidationSummaryOut
    issues: list[ValidationIssueOut]
