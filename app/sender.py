"""Email sender interface and local implementations."""

from typing import Protocol


class EmailSender(Protocol):
    def send(self, recipient: str, message_body: str) -> None: ...


class FakeEmailSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, recipient: str, message_body: str) -> None:
        self.sent.append((recipient, message_body))


class ConsoleEmailSender:
    def send(self, recipient: str, message_body: str) -> None:
        print(f"Sending email to {recipient}: {message_body}")
