from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class DashboardStatItem(BaseModel):
    key: str
    title: str
    value: str
    raw_value: float
    change: str
    description: str
    trend: Literal["up", "down"]


class MonthlyBookingPoint(BaseModel):
    month: str
    bookings: int


class BookingStatusPoint(BaseModel):
    name: str
    value: int


class DashboardChartsResponse(BaseModel):
    monthly_bookings: list[MonthlyBookingPoint]
    booking_status: list[BookingStatusPoint]


class DashboardActivityItem(BaseModel):
    id: str
    action_type: str
    title: str
    description: str
    time: str
    created_at: datetime


class DashboardOverviewResponse(BaseModel):
    role: str
    role_key: str
    heading: str
    description: str
    stats: list[DashboardStatItem]
    charts: DashboardChartsResponse
    recent_activity: list[DashboardActivityItem]


class DashboardSearchItem(BaseModel):
    id: str
    type: str
    title: str
    subtitle: str | None = None
    path: str


class DashboardSearchResponse(BaseModel):
    query: str
    results: list[DashboardSearchItem]
