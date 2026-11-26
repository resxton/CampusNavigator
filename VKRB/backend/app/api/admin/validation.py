"""
Admin endpoints for the server-side data validation report (read-only; saving is never blocked).

GET /admin/validation?structure_id=&severity=&code=  — report on the whole campus (severity may repeat)
GET /admin/plans/{plan_id}/validation                — issues that touch the plan (404 for an unknown plan)
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_db
from app.models import Plan
from app.schemas.validation import Severity, ValidationIssueOut, ValidationReportOut, ValidationSummaryOut
from app.services import validation

router = APIRouter(prefix="/admin", tags=["admin-validation"], dependencies=[Depends(get_current_admin)])


def _report(issues: list[validation.Issue]) -> ValidationReportOut:
    return ValidationReportOut(
        generated_at=validation.now_utc(),
        summary=ValidationSummaryOut(**validation.summarize(issues)),
        issues=[ValidationIssueOut(**{k: v for k, v in vars(i).items() if k != "plan_ids"}) for i in issues],
    )


@router.get("/validation", response_model=ValidationReportOut)
def campus_validation(
    structure_id: Optional[int] = None,
    severity: list[Severity] = Query(default=[]),
    code: Optional[str] = None,
    db: Session = Depends(get_db),
):
    issues = validation.validate(validation.load_snapshot(db))
    return _report(validation.filter_issues(issues, structure_id=structure_id, severities=severity, code=code))


@router.get("/plans/{plan_id}/validation", response_model=ValidationReportOut)
def plan_validation(plan_id: int, db: Session = Depends(get_db)):
    if db.get(Plan, plan_id) is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    snapshot = validation.load_snapshot(db)
    return _report(validation.plan_issues(snapshot, validation.validate(snapshot), plan_id))
