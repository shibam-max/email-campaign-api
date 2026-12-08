# Email Campaign API

A FastAPI service that accepts CSV uploads of email addresses and sends a plain-text message
to valid, unique recipients in the background. Campaign progress and recipient statuses are
available through the API.

## Requirements

- Python 3.11+
- `pip`
- Docker (optional)

## Set up

From the project root, create a virtual environment and install the listed dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Run

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` to try the endpoints. Upload `test_emails.csv` with a
plain-text message and an `x-user-id` header to `POST /v1/campaigns`. Use the returned ID
with `GET /v1/campaigns/{campaign_id}` to check progress or
`GET /v1/campaigns/{campaign_id}/recipients` to inspect recipient statuses.

The configured console sender simulates delivery and prints each send to the server
terminal; it does not deliver real email.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Optional container run

```powershell
docker build -t email-campaign-api .
docker run --rm -p 8000:8000 email-campaign-api
```
