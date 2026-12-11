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
    """Запрос не выполнить, повтор не может"""
    pass


class AIConfigError(AIError):
    """Проблема настройки: ключ, модель, баланс. Нужен человек"""
    pass


class AIUnavailable(AIError):
    """Временная недоступность: повторить позже"""
    pass



@dataclass
class AICompletion:
    text: str
    model: str
    prompt_token: int
    completion_tokens: int


def make_client() -> AsyncOpenAI:
    if not settings.openai_api_key:
        raise AIConfigError("OPENAI_API_KEY not set")
    return AsyncOpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.openai_timeout,
        max_retries=0
    )


def _retry_after(error: RateLimitError) -> float | None:
    value = error.response.headers.get('retry-after')
    try:
        return float(value) if value else None
    except ValueError:
        return None

def _backoff(attempt: int) -> float:
    return min(2 ** (attempt - 1) + random.uniform(0, 1), 30)


async def complete(system: str, user: str) -> AICompletion:
    client = make_client()
    params = {
        'model': settings.openai_model,
        'messages': [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': user},
        ],
        'max_completion_tokens': settings.openai_max_tokens,
    }
    if settings.openai_temperature is not None:
        params['temperature'] = settings.openai_temperature

    try:
        for attempt in range(1, settings.openai_max_retries + 2):
            try:
                resp = await client.chat.completions.create(**params)
                choice = resp.choices[0]
                text = (choice.message.content or '').strip()
                return AICompletion(
                    text=text,
                    model=resp.model,
                    prompt_token=resp.usage.prompt_tokens if resp.usage else 0,
                    completion_tokens=resp.usage.completion_tokens if resp.usage else 0
                )
            except RateLimitError as e:
                if e.code in ('insufficient_quota', 'credit_balance_exhausted'):
                    raise AIConfigError('Закончились деньги на балансе OpenAI') from e
                delay = _retry_after(e) or _backoff(attempt)
                last_error = e
            except (AuthenticationError, PermissionDeniedError, NotFoundError, BadRequestError) as e:
                raise AIConfigError(f'OpenAI: {e}') from e
            except (APIConnectionError, APITimeoutError, InternalServerError) as e:
                delay = _backoff(attempt)
                last_error = e

            if attempt > settings.openai_max_retries:
                raise AIUnavailable('OpenAI недоступен после макс. кол-ва повторов') from last_error
            logger.warning('OpenAI попытка № %s: %r', attempt, last_error)
            await asyncio.sleep(delay)
    finally:
        await client.close()





