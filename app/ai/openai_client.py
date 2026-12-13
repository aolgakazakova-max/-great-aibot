import asyncio
import logging
import random
from dataclasses import dataclass

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)

from app.config import settings


logger = logging.getLogger(__name__)


class AIError(Exception):
    """Общая ошибка при работе с OpenAI."""

    pass


class AIConfigError(AIError):
    """Ошибка настроек OpenAI: ключ, модель или баланс."""

    pass


class AIUnavailable(AIError):
    """Временная недоступность OpenAI."""

    pass


@dataclass
class AICompletion:
    text: str
    model: str
    prompt_token: int
    completion_tokens: int


def make_client() -> AsyncOpenAI:
    """Создать асинхронного клиента OpenAI."""

    if not settings.openai_api_key:
        raise AIConfigError("OPENAI_API_KEY not set")

    return AsyncOpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.openai_timeout,
        max_retries=0,
    )


def _retry_after(error: RateLimitError) -> float | None:
    """Получить время ожидания из ответа OpenAI."""

    value = error.response.headers.get("retry-after")

    try:
        return float(value) if value else None
    except (ValueError, TypeError):
        return None


def _backoff(attempt: int) -> float:
    """Рассчитать паузу перед повторным запросом."""

    return min(2 ** (attempt - 1) + random.uniform(0, 1), 30)


async def complete(system: str, user: str) -> AICompletion:
    """Отправить запрос в OpenAI и получить результат."""

    client = make_client()

    params = {
        "model": settings.openai_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_completion_tokens": settings.openai_max_tokens,
    }

    if settings.openai_temperature is not None:
        params["temperature"] = settings.openai_temperature

    try:
        for attempt in range(1, settings.openai_max_retries + 2):
            try:
                response = await client.chat.completions.create(**params)

                if not response.choices:
                    raise AIError("OpenAI вернул пустой ответ")

                choice = response.choices[0]
                text = (choice.message.content or "").strip()

                if not text:
                    raise AIError("OpenAI вернул пустой текст")

                return AICompletion(
                    text=text,
                    model=response.model,
                    prompt_token=(
                        response.usage.prompt_tokens
                        if response.usage else 0
                    ),
                    completion_tokens=(
                        response.usage.completion_tokens
                        if response.usage else 0
                    ),
                )

            except RateLimitError as error:
                if error.code in (
                    "insufficient_quota",
                    "credit_balance_exhausted",
                ):
                    raise AIConfigError(
                        "Закончились деньги на балансе OpenAI"
                    ) from error

                delay = _retry_after(error) or _backoff(attempt)
                last_error = error

            except (
                AuthenticationError,
                PermissionDeniedError,
                NotFoundError,
                BadRequestError,
            ) as error:
                raise AIConfigError(f"OpenAI: {error}") from error

            except (
                APIConnectionError,
                APITimeoutError,
                InternalServerError,
            ) as error:
                delay = _backoff(attempt)
                last_error = error

            if attempt > settings.openai_max_retries:
                raise AIUnavailable(
                    "OpenAI недоступен после максимального "
                    "количества повторов"
                ) from last_error

            logger.warning(
                "OpenAI попытка № %s: %r",
                attempt,
                last_error,
            )

            await asyncio.sleep(delay)

    finally:
        await client.close()