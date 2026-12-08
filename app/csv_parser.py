"""CSV parsing and email validation helpers."""

import csv
import io

from email_validator import EmailNotValidError, validate_email

from app.errors import AppError


def parse_email_csv(content: bytes) -> tuple[list[str], int]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(
            422,
            "invalid_input",
            "CSV file must be UTF-8 encoded.",
        ) from exc

    emails: list[str] = []
    seen: set[str] = set()
    skipped = 0

    try:
        rows = csv.reader(io.StringIO(text), strict=True)
        for row_number, row in enumerate(rows):
            if row_number == 0 and row and row[0].strip().casefold() in {"email", "emails"}:
                continue
            if not row or not row[0].strip():
                skipped += 1
                continue

            try:
                email = validate_email(row[0].strip(), check_deliverability=False).normalized
            except EmailNotValidError:
                skipped += 1
                continue

            key = email.casefold()
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
            emails.append(email)
    except csv.Error as exc:
        raise AppError(
            422,
            "invalid_input",
            "CSV file could not be parsed.",
        ) from exc

    return emails, skipped
