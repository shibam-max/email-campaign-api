"""User-scoped campaign and recipient persistence operations."""

from datetime import UTC, datetime

from sqlalchemy import case, exists, func, select, update
from sqlalchemy.orm import Session

from app.models import Campaign, Recipient


class CampaignRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_with_recipients(
        self,
        user_id: str,
        message_body: str,
        idempotency_key: str | None,
        emails: list[str],
        skipped: int,
    ) -> Campaign:
        campaign = Campaign(
            user_id=user_id,
            message_body=message_body,
            idempotency_key=idempotency_key,
            total=len(emails),
            skipped=skipped,
            status="queued",
        )
        campaign.recipients = [Recipient(email=email, status="pending") for email in emails]
        self.session.add(campaign)
        self.session.commit()
        self.session.refresh(campaign)
        return campaign

    def get(self, user_id: str, campaign_id: int) -> Campaign | None:
        return self.session.scalar(
            select(Campaign).where(Campaign.id == campaign_id, Campaign.user_id == user_id)
        )

    def get_by_key(self, user_id: str, idempotency_key: str) -> Campaign | None:
        return self.session.scalar(
            select(Campaign).where(
                Campaign.user_id == user_id,
                Campaign.idempotency_key == idempotency_key,
            )
        )

    def list_recipients(
        self,
        user_id: str,
        campaign_id: int,
        status: str | None,
        limit: int,
        cursor: int | None,
    ) -> tuple[list[Recipient], int | None]:
        query = (
            select(Recipient)
            .join(Campaign, Campaign.id == Recipient.campaign_id)
            .where(Campaign.id == campaign_id, Campaign.user_id == user_id)
        )
        if status is not None:
            query = query.where(Recipient.status == status)
        if cursor is not None:
            query = query.where(Recipient.id > cursor)

        rows = list(self.session.scalars(query.order_by(Recipient.id).limit(limit + 1)).all())
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = rows[-1].id
        return rows, next_cursor

    def get_status_counts(self, user_id: str, campaign_id: int) -> dict[str, int]:
        rows = self.session.execute(
            select(Recipient.status, func.count(Recipient.id))
            .join(Campaign, Campaign.id == Recipient.campaign_id)
            .where(Campaign.id == campaign_id, Campaign.user_id == user_id)
            .group_by(Recipient.status)
        )
        return {status: count for status, count in rows}

    def claim_batch(
        self,
        user_id: str,
        campaign_id: int,
        limit: int,
    ) -> list[Recipient]:
        self.session.execute(
            update(Campaign)
            .where(
                Campaign.id == campaign_id,
                Campaign.user_id == user_id,
                Campaign.status.in_(("queued", "sending")),
            )
            .values(
                status="sending",
                started_at=func.coalesce(Campaign.started_at, func.current_timestamp()),
            )
        )
        recipient_ids = self.session.scalars(
            select(Recipient.id)
            .join(Campaign, Campaign.id == Recipient.campaign_id)
            .where(
                Campaign.id == campaign_id,
                Campaign.user_id == user_id,
                Campaign.status == "sending",
                Recipient.status == "pending",
            )
            .order_by(Recipient.id)
            .limit(limit)
        ).all()

        claimed_ids: list[int] = []
        for recipient_id in recipient_ids:
            result = self.session.execute(
                update(Recipient)
                .where(
                    Recipient.id == recipient_id,
                    Recipient.campaign_id == campaign_id,
                    Recipient.status == "pending",
                )
                .values(status="sending", attempts=Recipient.attempts + 1)
            )
            if result.rowcount:
                claimed_ids.append(recipient_id)

        self.session.commit()
        if not claimed_ids:
            return []
        return list(
            self.session.scalars(
                select(Recipient)
                .join(Campaign, Campaign.id == Recipient.campaign_id)
                .where(
                    Campaign.id == campaign_id,
                    Campaign.user_id == user_id,
                    Recipient.id.in_(claimed_ids),
                )
                .order_by(Recipient.id)
            ).all()
        )

    def increment_attempts(
        self,
        user_id: str,
        campaign_id: int,
        recipient_id: int,
        last_error: str,
    ) -> bool:
        result = self.session.execute(
            update(Recipient)
            .where(
                Recipient.id == recipient_id,
                Recipient.campaign_id == campaign_id,
                Recipient.status == "sending",
                Recipient.campaign_id.in_(
                    select(Campaign.id).where(
                        Campaign.id == campaign_id,
                        Campaign.user_id == user_id,
                    )
                ),
            )
            .values(attempts=Recipient.attempts + 1, last_error=last_error)
        )
        self.session.commit()
        return bool(result.rowcount)

    def mark_sent(self, user_id: str, campaign_id: int, recipient_id: int) -> bool:
        result = self.session.execute(
            update(Recipient)
            .where(
                Recipient.id == recipient_id,
                Recipient.campaign_id == campaign_id,
                Recipient.status == "sending",
                Recipient.campaign_id.in_(
                    select(Campaign.id).where(
                        Campaign.id == campaign_id,
                        Campaign.user_id == user_id,
                    )
                ),
            )
            .values(status="sent", sent_at=datetime.now(UTC), last_error=None)
        )
        if result.rowcount:
            self.session.execute(
                update(Campaign)
                .where(Campaign.id == campaign_id, Campaign.user_id == user_id)
                .values(sent_count=Campaign.sent_count + 1)
            )
        self.session.commit()
        return bool(result.rowcount)

    def mark_failed(
        self,
        user_id: str,
        campaign_id: int,
        recipient_id: int,
        last_error: str,
    ) -> bool:
        result = self.session.execute(
            update(Recipient)
            .where(
                Recipient.id == recipient_id,
                Recipient.campaign_id == campaign_id,
                Recipient.status == "sending",
                Recipient.campaign_id.in_(
                    select(Campaign.id).where(
                        Campaign.id == campaign_id,
                        Campaign.user_id == user_id,
                    )
                ),
            )
            .values(status="failed", last_error=last_error)
        )
        self.session.commit()
        return bool(result.rowcount)

    def has_pending(self, user_id: str, campaign_id: int) -> bool:
        return bool(
            self.session.scalar(
                select(
                    exists().where(
                        Recipient.campaign_id == campaign_id,
                        Recipient.status == "pending",
                        Recipient.campaign_id.in_(
                            select(Campaign.id).where(
                                Campaign.id == campaign_id,
                                Campaign.user_id == user_id,
                            )
                        ),
                    )
                )
            )
        )

    def finalize_campaign(self, user_id: str, campaign_id: int) -> bool:
        active_recipients = exists(
            select(Recipient.id).where(
                Recipient.campaign_id == campaign_id,
                Recipient.status.in_(("pending", "sending")),
            )
        )
        failed_recipients = exists(
            select(Recipient.id).where(
                Recipient.campaign_id == campaign_id,
                Recipient.status == "failed",
            )
        )
        result = self.session.execute(
            update(Campaign)
            .where(
                Campaign.id == campaign_id,
                Campaign.user_id == user_id,
                Campaign.status.in_(("queued", "sending")),
                ~active_recipients,
            )
            .values(
                status=case(
                    (failed_recipients, "completed_with_errors"),
                    else_="completed",
                ),
                completed_at=func.current_timestamp(),
            )
        )
        self.session.commit()
        return bool(result.rowcount)
