from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from app.db import get_db
from app.main import create_app
from app.sender import FakeEmailSender
from app.services import CampaignService
from app.worker import CampaignWorker


@pytest.fixture
def campaign_client() -> Iterator[tuple[TestClient, FakeEmailSender, sessionmaker]]:
    engine = create_engine(
        f"sqlite:///file:campaign_test_{uuid4().hex}?mode=memory&cache=shared&uri=true",
        connect_args={"check_same_thread": False},
        poolclass=QueuePool,
    )
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    sender = FakeEmailSender()
    application = create_app(sender=sender, session_factory=session_factory)

    def override_get_db():
        with session_factory() as session:
            yield session

    application.dependency_overrides[get_db] = override_get_db
    with TestClient(application) as client:
        yield client, sender, session_factory
    engine.dispose()


def test_request_validation_uses_error_format(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    client, _, _ = campaign_client
    response = client.get("/v1/campaigns/not-an-id", headers={"x-user-id": "user-1"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert "issues" in response.json()["error"]["details"]


def test_rejects_non_csv_upload(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    client, _, _ = campaign_client
    response = client.post(
        "/v1/campaigns",
        headers={"x-user-id": "user-1"},
        files={"file": ("emails.txt", b"person@example.com", "text/plain")},
        data={"message": "Hello"},
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_rejects_upload_over_10_mb(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    client, _, _ = campaign_client
    response = client.post(
        "/v1/campaigns",
        headers={"x-user-id": "user-1"},
        files={"file": ("emails.csv", b"a" * (10 * 1024 * 1024 + 1), "text/csv")},
        data={"message": "Hello"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_rejects_csv_without_valid_addresses(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    client, _, _ = campaign_client
    response = client.post(
        "/v1/campaigns",
        headers={"x-user-id": "user-1"},
        files={"file": ("emails.csv", b"email\nnot-an-email\n", "text/csv")},
        data={"message": "Hello"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "no_valid_emails"


def test_malformed_csv_is_invalid_input(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    client, _, _ = campaign_client
    response = client.post(
        "/v1/campaigns",
        headers={"x-user-id": "user-1"},
        files={"file": ("emails.csv", b'"unterminated\n', "text/csv")},
        data={"message": "Hello"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"


def test_create_idempotency_progress_and_recipient_pagination(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    client, sender, _ = campaign_client
    upload = b"email\nfirst@example.com\nsecond@example.com\nfirst@example.com\nbad\n"
    response = client.post(
        "/v1/campaigns",
        headers={"x-user-id": "user-1", "Idempotency-Key": "campaign-1"},
        files={"file": ("emails.csv", upload, "text/csv")},
        data={"message": "Hello"},
    )

    assert response.status_code == 202
    created = response.json()
    assert created["total"] == 2
    assert created["skipped"] == 2

    client.app.state.campaign_worker._jobs.join()
    progress = client.get(
        f"/v1/campaigns/{created['id']}",
        headers={"x-user-id": "user-1"},
    ).json()

    assert progress["status"] == "completed"
    assert progress["total_sent"] == 2
    assert progress["failed"] == 0
    assert progress["pending"] == 0
    assert progress["skipped"] == 2
    assert progress["percent"] == 100
    assert progress["started_at"] is not None
    assert progress["completed_at"] is not None
    assert len(sender.sent) == 2

    first_page = client.get(
        f"/v1/campaigns/{created['id']}/recipients?limit=1",
        headers={"x-user-id": "user-1"},
    ).json()
    assert len(first_page["items"]) == 1
    assert first_page["next_cursor"] is not None
    second_page = client.get(
        f"/v1/campaigns/{created['id']}/recipients?limit=1&cursor={first_page['next_cursor']}",
        headers={"x-user-id": "user-1"},
    ).json()
    assert len(second_page["items"]) == 1
    assert second_page["next_cursor"] is None

    replay = client.post(
        "/v1/campaigns",
        headers={"x-user-id": "user-1", "Idempotency-Key": "campaign-1"},
        files={"file": ("emails.csv", b"other@example.com\n", "text/csv")},
        data={"message": "Different message"},
    )
    assert replay.status_code == 202
    assert replay.json()["id"] == created["id"]

    hidden = client.get(
        f"/v1/campaigns/{created['id']}",
        headers={"x-user-id": "another-user"},
    )
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "not_found"


def test_worker_retries_twice_and_records_attempt_count(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    _, _, session_factory = campaign_client

    class FailTwiceSender:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, recipient: str, message_body: str) -> None:
            self.calls += 1
            if self.calls < 3:
                raise RuntimeError("temporary")

    with session_factory() as session:
        campaign = CampaignService(session).create(
            user_id="retry-user",
            message_body="Hello",
            csv_content=b"recipient@example.com\n",
        )
        campaign_id = campaign.id

    retry_sender = FailTwiceSender()
    worker = CampaignWorker(session_factory, retry_sender, base_delay=0)
    assert worker.run_once("retry-user", campaign_id) is False
    assert retry_sender.calls == 3

    with session_factory() as session:
        progress = CampaignService(session).get_progress("retry-user", campaign_id)
        recipients = CampaignService(session).list_recipients(
            "retry-user",
            campaign_id,
            status="sent",
            limit=10,
            cursor=None,
        )

    assert progress.status == "completed"
    assert progress.total_sent == 1
    assert recipients.items[0].attempts == 3


def test_worker_marks_failed_after_retry_exhaustion(
    campaign_client: tuple[TestClient, FakeEmailSender, sessionmaker],
) -> None:
    _, _, session_factory = campaign_client

    class AlwaysFailSender:
        def send(self, recipient: str, message_body: str) -> None:
            raise RuntimeError("delivery failed")

    with session_factory() as session:
        campaign = CampaignService(session).create(
            user_id="failed-user",
            message_body="Hello",
            csv_content=b"recipient@example.com\n",
        )
        campaign_id = campaign.id

    worker = CampaignWorker(session_factory, AlwaysFailSender(), base_delay=0)
    assert worker.run_once("failed-user", campaign_id) is False

    with session_factory() as session:
        progress = CampaignService(session).get_progress("failed-user", campaign_id)
        recipients = CampaignService(session).list_recipients(
            "failed-user",
            campaign_id,
            status="failed",
            limit=10,
            cursor=None,
        )

    assert progress.status == "completed_with_errors"
    assert progress.failed == 1
    assert progress.pending == 0
    assert recipients.items[0].attempts == 3
    assert recipients.items[0].last_error == "delivery failed"
