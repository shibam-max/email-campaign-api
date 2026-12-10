"""Campaign API routes."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Header, Path, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import UnsupportedMedia
from app.schemas import (
    CampaignCreated,
    CampaignDraftRequest,
    CampaignDraftResponse,
    CampaignProgress,
    RecipientPage,
)
from app.services import MAX_CSV_FILE_SIZE, CampaignService

router = APIRouter(prefix="/v1/campaigns", tags=["campaigns"])
ai_router = APIRouter(prefix="/v1/ai", tags=["ai"])


@ai_router.post("/campaign-drafts", response_model=CampaignDraftResponse)
async def generate_campaign_draft(
    payload: CampaignDraftRequest,
    request: Request,
) -> CampaignDraftResponse:
    return await request.app.state.campaign_draft_service.generate(payload)


@router.post("", response_model=CampaignCreated, status_code=202)
async def create_campaign(
    request: Request,
    file: Annotated[UploadFile, File()],
    message: Annotated[str, Form()],
    user_id: Annotated[str, Header(alias="x-user-id", min_length=1)],
    session: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=255),
    ] = None,
) -> CampaignCreated:
    content_type = (file.content_type or "").split(";", maxsplit=1)[0].strip().lower()
    if content_type not in {"text/csv", "application/csv"}:
        raise UnsupportedMedia()

    content = await file.read(MAX_CSV_FILE_SIZE + 1)
    campaign = CampaignService(session).create(
        user_id=user_id,
        message_body=message,
        csv_content=content,
        idempotency_key=idempotency_key,
    )
    request.app.state.campaign_worker.enqueue(user_id, campaign.id)
    return CampaignCreated(
        id=campaign.id,
        status=campaign.status,
        total=campaign.total,
        skipped=campaign.skipped,
    )


@router.get("/{campaign_id}", response_model=CampaignProgress)
def get_campaign_progress(
    campaign_id: Annotated[int, Path(ge=1)],
    user_id: Annotated[str, Header(alias="x-user-id", min_length=1)],
    session: Annotated[Session, Depends(get_db)],
) -> CampaignProgress:
    return CampaignService(session).get_progress(user_id, campaign_id)


@router.get("/{campaign_id}/recipients", response_model=RecipientPage)
def get_campaign_recipients(
    campaign_id: Annotated[int, Path(ge=1)],
    user_id: Annotated[str, Header(alias="x-user-id", min_length=1)],
    session: Annotated[Session, Depends(get_db)],
    status: Annotated[
        Literal["pending", "sending", "sent", "failed"] | None,
        Query(),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[int | None, Query(ge=0)] = None,
) -> RecipientPage:
    return CampaignService(session).list_recipients(
        user_id=user_id,
        campaign_id=campaign_id,
        status=status,
        limit=limit,
        cursor=cursor,
    )
