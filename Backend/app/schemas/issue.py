from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IssueStatusType = Literal["open", "investigating", "resolved", "dismissed"]


class ReportedIssueCreate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    subject: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=10, max_length=2000)
    target_type: str | None = Field(default=None, alias="targetType", max_length=50)
    target_id: str | None = Field(default=None, alias="targetId")


class ReportedIssueUpdate(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    status: IssueStatusType
    resolution_notes: str | None = Field(
        default=None,
        alias="resolutionNotes",
        max_length=1000,
    )


class ReportedIssueResponse(BaseModel):
    id: str
    reporter_id: str
    reporter_name: str | None = None
    subject: str
    description: str
    target_type: str | None = None
    target_id: str | None = None
    status: str
    resolution_notes: str | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class PaginatedReportedIssuesResponse(BaseModel):
    items: list[ReportedIssueResponse]
    total: int
    limit: int
    offset: int
