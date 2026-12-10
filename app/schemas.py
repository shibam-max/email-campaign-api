"""Pydantic response schemas."""

from datetime import datetime

from pydantic import BaseModel, Field


class CampaignDraftRequest(BaseModel):
    goal: str = Field(min_length=3, max_length=1000)
    audience: str = Field(min_length=2, max_length=500)
    tone: str = Field(min_length=2, max_length=100)


class CampaignDraftResponse(BaseModel):
    draft: str
    model: str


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
