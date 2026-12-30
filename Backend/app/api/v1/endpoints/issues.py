from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_user_role_names, require_roles
from app.core.constants import ROLE_MODERATOR, ROLE_SUPER_ADMIN
from app.database.session import get_db
from app.models.reported_issue import ReportedIssue
from app.models.user import User
from app.schemas.issue import (
    PaginatedReportedIssuesResponse,
    ReportedIssueCreate,
    ReportedIssueResponse,
    ReportedIssueUpdate,
)
from app.services.activity_service import log_activity, notify_staff
from app.services.admin_service import update_reported_issue


router = APIRouter(
    prefix="/issues",
    tags=["Reported Issues"],
)


def _serialize_issues_batch(
    db: Session,
    issues: list[ReportedIssue],
) -> list[ReportedIssueResponse]:
    if not issues:
        return []

    reporter_ids = {i.reporter_id for i in issues if i.reporter_id is not None}
    reporters = (
        {
            u.id: u
            for u in db.scalars(select(User).where(User.id.in_(reporter_ids))).all()
        }
        if reporter_ids
        else {}
    )

    responses: list[ReportedIssueResponse] = []
    for issue in issues:
        reporter = reporters.get(issue.reporter_id)
        responses.append(
            ReportedIssueResponse(
                id=str(issue.id),
                reporter_id=str(issue.reporter_id),
                reporter_name=(
                    f"{reporter.first_name} {reporter.last_name}".strip()
                    if reporter
                    else None
                ),
                subject=issue.subject,
                description=issue.description,
                target_type=issue.target_type,
                target_id=str(issue.target_id) if issue.target_id else None,
                status=issue.status,
                resolution_notes=issue.resolution_notes,
                resolved_by=str(issue.resolved_by) if issue.resolved_by else None,
                resolved_at=issue.resolved_at,
                created_at=issue.created_at,
                updated_at=issue.updated_at,
            )
        )
    return responses


def _serialize_issue(db: Session, issue: ReportedIssue) -> ReportedIssueResponse:
    return _serialize_issues_batch(db, [issue])[0]


@router.post("", response_model=ReportedIssueResponse, status_code=status.HTTP_201_CREATED)
def report_issue(
    payload: ReportedIssueCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_uuid: UUID | None = None
    if payload.target_id:
        try:
            target_uuid = UUID(payload.target_id)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid targetId format",
            )

    issue = ReportedIssue(
        reporter_id=current_user.id,
        subject=payload.subject,
        description=payload.description,
        target_type=payload.target_type,
        target_id=target_uuid,
        status="open",
    )
    try:
        db.add(issue)
        db.flush()
        log_activity(
            db,
            action_type="issue_reported",
            title="New issue reported",
            description=f"Issue '{issue.subject}' was reported.",
            actor_id=current_user.id,
            target_user_id=current_user.id,
            entity_type="reported_issue",
            entity_id=issue.id,
        )
        notify_staff(
            db,
            title="New reported issue",
            message=f"{current_user.first_name} reported: {issue.subject}",
            notification_type="issue",
        )
        db.commit()
        db.refresh(issue)
    except Exception:
        db.rollback()
        raise

    return _serialize_issue(db, issue)


@router.get("", response_model=PaginatedReportedIssuesResponse)
def list_issues(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    roles = get_user_role_names(db, current_user.id)
    is_staff = any(r in (ROLE_MODERATOR, ROLE_SUPER_ADMIN) for r in roles)
    stmt = select(ReportedIssue)
    if not is_staff:
        stmt = stmt.where(ReportedIssue.reporter_id == current_user.id)
    if status_filter:
        stmt = stmt.where(ReportedIssue.status == status_filter)

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    items = list(
        db.scalars(
            stmt.order_by(ReportedIssue.created_at.desc(), ReportedIssue.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return PaginatedReportedIssuesResponse(
        items=_serialize_issues_batch(db, items),
        total=total,
        limit=limit,
        offset=offset,
    )


@router.patch("/{issue_id}", response_model=ReportedIssueResponse)
def resolve_issue(
    issue_id: UUID,
    payload: ReportedIssueUpdate,
    actor: User = Depends(require_roles(ROLE_MODERATOR, ROLE_SUPER_ADMIN)),
    db: Session = Depends(get_db),
):
    try:
        issue = update_reported_issue(
            db=db,
            issue_id=issue_id,
            actor_id=actor.id,
            status=payload.status,
            resolution_notes=payload.resolution_notes,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )
    return _serialize_issue(db, issue)
