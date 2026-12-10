"""Campaign use cases."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import ChatCompletionProvider
from app.csv_parser import parse_email_csv
from app.errors import BadRequest, NotFound, PayloadTooLarge
from app.models import Campaign
from app.repository import CampaignRepository
from app.schemas import (
    CampaignDraftRequest,
    CampaignDraftResponse,
    CampaignProgress,
    RecipientPage,
    RecipientResponse,
)

MAX_CSV_FILE_SIZE = 10 * 1024 * 1024


class CampaignDraftService:
    def __init__(self, provider: ChatCompletionProvider) -> None:
        self.provider = provider

    async def generate(self, request: CampaignDraftRequest) -> CampaignDraftResponse:
        draft = await self.provider.complete(
            system_prompt=(
                "Write a concise, helpful plain-text email campaign message. "
                "Do not invent product facts, discounts, or claims. "
                "Return only the message body, with no analysis or markdown."
            ),
            user_prompt=(
                f"Campaign goal: {request.goal}\n"
                f"Intended audience: {request.audience}\n"
                f"Requested tone: {request.tone}"
            ),
        )
        return CampaignDraftResponse(draft=draft, model=self.provider.model_name)


class CampaignService:
    def __init__(self, session: Session) -> None:
        self.repository = CampaignRepository(session)

    def create(
        self,
        user_id: str,
        message_body: str,
        csv_content: bytes,
        idempotency_key: str | None = None,
    ) -> Campaign:
        if len(csv_content) > MAX_CSV_FILE_SIZE:
            raise PayloadTooLarge()

        if idempotency_key is not None:
            existing = self.repository.get_by_key(user_id, idempotency_key)
            if existing is not None:
                return existing

        emails, skipped = parse_email_csv(csv_content)
        if not emails:
            raise BadRequest(
                "The CSV contains no valid email addresses.",
                details={"skipped": skipped},
                code="no_valid_emails",
            )

        try:
            return self.repository.create_with_recipients(
                user_id=user_id,
                message_body=message_body,
                idempotency_key=idempotency_key,
                emails=emails,
                skipped=skipped,
            )
        except IntegrityError:
            self.repository.session.rollback()
            if idempotency_key is not None:
                existing = self.repository.get_by_key(user_id, idempotency_key)
                if existing is not None:
                    return existing
            raise

    def get_progress(self, user_id: str, campaign_id: int) -> CampaignProgress:
        campaign = self._get_campaign(user_id, campaign_id)
        counts = self.repository.get_status_counts(user_id, campaign_id)
        sent = counts.get("sent", 0)
        failed = counts.get("failed", 0)
        pending = counts.get("pending", 0) + counts.get("sending", 0)
        completed_count = sent + failed
        percent = round(completed_count * 100 / campaign.total, 2) if campaign.total else 0.0
        return CampaignProgress(
            id=campaign.id,
            status=campaign.status,
            total_sent=campaign.sent_count,
            failed=failed,
            skipped=campaign.skipped,
            pending=pending,
            percent=percent,
            started_at=campaign.started_at,
            completed_at=campaign.completed_at,
        )

    def list_recipients(
        self,
        user_id: str,
        campaign_id: int,
        status: str | None,
        limit: int,
        cursor: int | None,
    ) -> RecipientPage:
        self._get_campaign(user_id, campaign_id)
        recipients, next_cursor = self.repository.list_recipients(
            user_id,
            campaign_id,
            status,
            limit,
            cursor,
        )
        return RecipientPage(
            items=[
                RecipientResponse(
                    id=recipient.id,
                    email=recipient.email,
                    status=recipient.status,
                    attempts=recipient.attempts,
                    last_error=recipient.last_error,
                    sent_at=recipient.sent_at,
                )
                for recipient in recipients
            ],
            next_cursor=next_cursor,
        )

    def _get_campaign(self, user_id: str, campaign_id: int) -> Campaign:
        campaign = self.repository.get(user_id, campaign_id)
        if campaign is None:
            raise NotFound()
        return campaign
