# Email Campaign API

A FastAPI service that accepts CSV uploads of email addresses and sends a plain-text message
to valid, unique recipients in the background. Campaign progress and recipient statuses are
available through the API. An optional AI assistant creates editable campaign drafts from a
goal, audience, and tone; drafts are returned for review and are never sent automatically.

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

## AI campaign draft assistant

The `POST /v1/ai/campaign-drafts` endpoint uses an OpenAI-compatible chat-completions API.
Configure the provider before starting the API:

```powershell
$env:AI_API_KEY = "your-provider-api-key"
$env:AI_API_BASE_URL = "https://api.openai.com/v1"
$env:AI_MODEL = "gpt-4o-mini"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

`AI_API_BASE_URL` and `AI_MODEL` can point to another OpenAI-compatible service. The API key
is sent only to that configured provider by the running application. Draft requests contain
the campaign goal, intended audience, and tone, so avoid including private or sensitive
information. If AI settings are missing, campaign operations still work and the draft
endpoint returns a configuration error.

Example request:

```powershell
curl.exe -X POST http://127.0.0.1:8000/v1/ai/campaign-drafts `
  -H "Content-Type: application/json" `
  -d '{\"goal\":\"Announce our spring collection\",\"audience\":\"Existing customers\",\"tone\":\"Warm and concise\"}'
```

The response contains a `draft` and the configured `model`. Review and edit the text before
submitting it as the message in `POST /v1/campaigns`.

## Architecture

```mermaid
flowchart LR
    Client[Client / Swagger UI]
    API[FastAPI routers]
    CampaignService[Campaign service]
    DraftService[Campaign draft service]
    Repository[Campaign repository]
    DB[(SQLite)]
    Queue[In-process job queue]
    Worker[Background worker]
    Sender[EmailSender interface]
    ConsoleSender[Console sender]
    AIProvider[OpenAI-compatible chat API]

    Client -->|CSV + message| API
    API --> CampaignService
    CampaignService --> Repository
    Repository --> DB
    API -->|enqueue campaign| Queue
    Queue --> Worker
    Worker --> Repository
    Worker --> Sender
    Sender --> ConsoleSender
    Client -->|goal + audience + tone| API
    API --> DraftService
    DraftService --> AIProvider
    DraftService -->|editable draft| API
```

Campaign requests are validated in the router and service, persisted through the repository,
then queued for the background worker. The worker claims pending recipients, retries failures,
updates recipient and campaign state, and sends via the `EmailSender` interface. The AI draft
path is separate: the draft service builds the model instruction, calls the injectable
chat-completions provider, and returns generated text without persisting or sending it.
SQLite access is user-scoped for campaign data. The background queue is in-process, so queued
work is not durable across process restarts.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

AI tests use an injected fake provider and do not require a live model or API key.

## Optional container run

```powershell
docker build -t email-campaign-api .
docker run --rm -p 8000:8000 email-campaign-api
```
