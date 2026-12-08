"""Pydantic response schemas."""

from datetime import datetime

from pydantic import BaseModel


class CampaignCreated(BaseModel):
    id: int
    status: str
    total: int
    skipped: int


class CampaignProgress(BaseModel):
    id: int
    status: str
    total_sent: int
    failed: int
    skipped: int
    pending: int
    percent: float
    started_at: datetime | None
    completed_at: datetime | None


class RecipientResponse(BaseModel):
    id: int
    email: str
    status: str
    attempts: int
    last_error: str | None
    sent_at: datetime | None


class RecipientPage(BaseModel):
    items: list[RecipientResponse]
    next_cursor: int | None
