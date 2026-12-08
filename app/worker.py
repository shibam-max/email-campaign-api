"""Batch-based campaign delivery worker."""

import logging
import threading
from queue import Empty, Queue

from sqlalchemy.orm import Session, sessionmaker

from app.repository import CampaignRepository
from app.sender import EmailSender

logger = logging.getLogger(__name__)
CampaignJob = tuple[str, int]


class CampaignWorker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        sender: EmailSender,
        batch_size: int = 100,
        max_retries: int = 2,
        base_delay: float = 1.0,
    ) -> None:
        self.session_factory = session_factory
        self.sender = sender
        self.batch_size = batch_size
        self.max_retries = max_retries
        self.base_delay = base_delay
        self._jobs: Queue[CampaignJob] = Queue()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="campaign-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join()

    def enqueue(self, user_id: str, campaign_id: int) -> None:
        self._jobs.put((user_id, campaign_id))

    def run_once(self, user_id: str, campaign_id: int) -> bool:
        with self.session_factory() as session:
            repository = CampaignRepository(session)
            campaign = repository.get(user_id, campaign_id)
            if campaign is None:
                return False
            message_body = campaign.message_body
            recipients = repository.claim_batch(user_id, campaign_id, self.batch_size)

            for recipient in recipients:
                last_error = ""
                for retry_number in range(self.max_retries + 1):
                    try:
                        self.sender.send(recipient.email, message_body)
                    except Exception as exc:  # noqa: BLE001
                        last_error = str(exc) or exc.__class__.__name__
                        if retry_number < self.max_retries:
                            repository.increment_attempts(
                                user_id,
                                campaign_id,
                                recipient.id,
                                last_error,
                            )
                            self._stop_event.wait(self.base_delay * (2**retry_number))
                        else:
                            repository.mark_failed(
                                user_id,
                                campaign_id,
                                recipient.id,
                                last_error,
                            )
                    else:
                        repository.mark_sent(user_id, campaign_id, recipient.id)
                        break

            repository.finalize_campaign(user_id, campaign_id)
            return repository.has_pending(user_id, campaign_id)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                user_id, campaign_id = self._jobs.get(timeout=0.25)
            except Empty:
                continue
            try:
                if self.run_once(user_id, campaign_id):
                    self.enqueue(user_id, campaign_id)
            except Exception:
                logger.exception(
                    "Campaign worker failed for campaign %s belonging to user %s",
                    campaign_id,
                    user_id,
                )
            finally:
                self._jobs.task_done()
