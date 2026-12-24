from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_primary_role_key,
    get_user_role_names,
)
from app.database.session import get_db
from app.models.user import User
from app.schemas.dashboard import (
    DashboardActivityItem,
    DashboardChartsResponse,
    DashboardOverviewResponse,
    DashboardSearchResponse,
    DashboardStatItem,
)
from app.services.dashboard_service import (
    get_dashboard_activity,
    get_dashboard_charts,
    get_dashboard_overview,
    get_dashboard_stats,
    search_dashboard,
)


router = APIRouter(
    prefix="/dashboard",
    tags=["Dashboard"],
)


@router.get("/overview", response_model=DashboardOverviewResponse)
def overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Complete role-aware dashboard payload (stats, charts, recent activity).
    """
    return get_dashboard_overview(db, current_user)


@router.get("/stats", response_model=list[DashboardStatItem])
def stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    roles = get_user_role_names(db, current_user.id)
    role_key = get_primary_role_key(roles)
    _, _, items = get_dashboard_stats(db, current_user, role_key)
    return items


@router.get("/charts", response_model=DashboardChartsResponse)
def charts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    roles = get_user_role_names(db, current_user.id)
    role_key = get_primary_role_key(roles)
    return get_dashboard_charts(db, current_user, role_key)


@router.get("/activity", response_model=list[DashboardActivityItem])
def activity(
    limit: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    roles = get_user_role_names(db, current_user.id)
    role_key = get_primary_role_key(roles)
    return get_dashboard_activity(db, current_user, role_key, limit=limit)


@router.get("/search", response_model=DashboardSearchResponse)
def search(
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=15, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return search_dashboard(db, user=current_user, query=q, limit=limit)
