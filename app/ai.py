"""OpenAI-compatible chat-completion provider used for draft generation."""

import logging
import os
from typing import Protocol

import httpx

from app.errors import AppError

logger = logging.getLogger(__name__)


class ChatCompletionProvider(Protocol):
    model_name: str

    async def complete(self, system_prompt: str, user_prompt: str) -> str: ...


class AIProviderError(AppError):
    def __init__(self) -> None:
        super().__init__(
            502,
            "ai_provider_error",
            "The AI provider could not generate a draft.",
        )


class AIConfigurationError(AppError):
    def __init__(self) -> None:
        super().__init__(
            503,
            "ai_not_configured",
            "AI draft generation is not configured.",
        )


class OpenAICompatibleChatModel:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = (
            base_url or os.getenv("AI_API_BASE_URL", "https://api.openai.com/v1")
        ).rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("AI_API_KEY")
        self.model_name = model_name or os.getenv("AI_MODEL", "gpt-4o-mini")
        self.transport = transport

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        if not self.api_key:
            raise AIConfigurationError()

        headers = {"Authorization": f"Bearer {self.api_key}"}
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.7,
        }

        try:
            async with httpx.AsyncClient(
                timeout=30.0,
                transport=self.transport,
            ) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as exc:
            logger.warning("AI provider request timed out")
            raise AIProviderError() from exc
        except httpx.HTTPStatusError as exc:
            logger.warning("AI provider returned HTTP %s", exc.response.status_code)
            raise AIProviderError() from exc
        except (httpx.RequestError, ValueError) as exc:
            logger.warning("AI provider request or response failed: %s", exc.__class__.__name__)
            raise AIProviderError() from exc

        if not isinstance(data, dict):
            raise AIProviderError()
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise AIProviderError()
        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise AIProviderError()
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise AIProviderError()
        return content.strip()
