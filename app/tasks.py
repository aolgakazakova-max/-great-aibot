import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, TypeVar

from celery import chord, group
from langdetect import DetectorFactory, LangDetectException, detect
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError, RedisError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import FetchResult, NewsItemCreate
from app.ai.generator import generate_post
from app.ai.openai_client import AIError
from app.config import settings
from app.models import (
    Keyword,
    NewsItem,
    Post,
    PostStatus,
    SessionLocal,
    Source,
    SourceType,
    engine,
)
from app.news_parser.sites import SiteParseException, parse_site
from app.news_parser.telegram import parse_channel, parse_channels
from app.telegram.bot import TelegramNotConfigured
from app.telegram.publication import (
    PublicationError,
    publish_post as execute_publication,
)
from app.utils import claim_news, forget_news, make_redis
from celery_worker import celery_app


logger = logging.getLogger(__name__)

T = TypeVar('T')

TELEGRAM_TASK = 'collect_telegram'
TELEGRAM_QUEUE = 'collect_telegram'
SITE_CONCURRENCY = 5

# Временные ошибки сети, базы данных и Redis.
RETRY_ON = (
    OSError,
    OperationalError,
    InterfaceError,
    RedisConnectionError,
)


# ---------------------------------------------------------------------
# Сохранение новостей и защита от дубликатов
# ---------------------------------------------------------------------

async def _claim_all(
    redis: Redis | None,
    items: list[NewsItemCreate],
) -> tuple[list[NewsItemCreate], dict[str, str]]:
    """Получает Redis-блокировки для новостей."""

    claims: dict[str, str] = {}

    if redis is None:
        return items, claims

    try:
        for item in items:
            token = await claim_news(redis, item.id)

            if token is not None:
                claims[item.id] = token

    except RedisError as exc:
        logger.warning(
            'Redis недоступен, проверяем дубликаты через PostgreSQL: %s',
            exc,
        )
        return items, claims

    return [item for item in items if item.id in claims], claims


async def _release_all(
    redis: Redis | None,
    claims: dict[str, str],
) -> None:
    """Освобождает Redis-блокировки."""

    if redis is None:
        return

    for item_id, token in claims.items():
        try:
            await forget_news(redis, item_id, token)
        except RedisError as exc:
            logger.warning(
                'Не удалось освободить блокировку новости %s: %s',
                item_id,
                exc,
            )


async def save_news(
    session: AsyncSession,
    redis: Redis | None,
    items: list[NewsItemCreate],
) -> int:
    """Сохраняет новые новости. Дубликаты отсекает PostgreSQL."""

    unique = list({item.id: item for item in items}.values())
    fresh, claims = await _claim_all(redis, unique)

    try:
        if not fresh:
            return 0

        stmt = (
            pg_insert(NewsItem)
            .values([item.model_dump() for item in fresh])
            .on_conflict_do_nothing(index_elements=[NewsItem.id])
            .returning(NewsItem.id)
        )

        try:
            inserted = (await session.scalars(stmt)).all()
            await session.commit()
        except BaseException:
            await session.rollback()
            raise

        return len(inserted)

    finally:
        await _release_all(redis, claims)


# ---------------------------------------------------------------------
# Фильтрация новостей
# ---------------------------------------------------------------------

DetectorFactory.seed = 0


def _language(item: NewsItemCreate) -> str | None:
    text = ' '.join(
        part for part in (item.title, item.summary) if part
    )

    try:
        return detect(text).lower()
    except LangDetectException:
        return None


def filter_news(
    items: list[NewsItemCreate],
    *,
    languages: list[str] | None = None,
    sources: list[str] | None = None,
    keywords: list[str] | None = None,
) -> list[NewsItemCreate]:
    """Оставляет новости с нужным языком, источниками и ключевыми словами."""

    languages = (
        settings.filter_languages_list
        if languages is None
        else languages
    )
    sources = (
        settings.filter_sources_list
        if sources is None
        else sources
    )

    allowed_languages = {lang.lower() for lang in languages}
    allowed_sources = {name.casefold() for name in sources}
    allowed_keywords = [
        word.strip().casefold()
        for word in (keywords or [])
        if word.strip()
    ]

    result: list[NewsItemCreate] = []

    for item in items:
        if allowed_sources and item.source.casefold() not in allowed_sources:
            continue

        if allowed_languages and _language(item) not in allowed_languages:
            continue

        if allowed_keywords:
            text = ' '.join(
                part
                for part in (item.title, item.summary, item.raw_text or '')
                if part
            ).casefold()

            if not any(word in text for word in allowed_keywords):
                continue

        result.append(item)

    return result


# ---------------------------------------------------------------------
# Генерация постов
# ---------------------------------------------------------------------

async def get_news_without_posts(
    session: AsyncSession,
    limit: int,
) -> list[NewsItem]:
    """Получает новости, для которых ещё не созданы посты."""

    stmt = (
        select(NewsItem)
        .where(~NewsItem.posts.any())
        .order_by(NewsItem.published_at.desc())
        .limit(limit)
    )

    return list((await session.scalars(stmt)).all())


async def generate_one_post(
    session: AsyncSession,
    news: NewsItem,
) -> Post:
    """Генерирует и сохраняет один Telegram-пост."""

    post = Post(
        news_id=news.id,
        status=PostStatus.new,
    )

    session.add(post)

    try:
        result = await generate_post(news)

        post.content = result.text
        post.status = PostStatus.generated

    except AIError as exc:
        post.status = PostStatus.failed
        post.error_message = str(exc)

        logger.exception(
            'Ошибка генерации поста для новости %s',
            news.id,
        )

    await session.commit()

    return post


async def generate_posts_batch(
    session: AsyncSession,
    redis: Redis | None,
) -> dict[str, int]:
    """Генерирует посты для партии новостей."""

    news_items = await get_news_without_posts(
        session,
        limit=settings.generate_batch_size,
    )

    generated = 0
    failed = 0

    for news in news_items:
        post = await generate_one_post(session, news)

        if post.status == PostStatus.generated:
            generated += 1
        else:
            failed += 1

    logger.info(
        'Генерация завершена: успешно %d, ошибок %d',
        generated,
        failed,
    )

    return {
        'found': len(news_items),
        'generated': generated,
        'failed': failed,
    }


# ---------------------------------------------------------------------
# Сбор источников
# ---------------------------------------------------------------------

async def _enabled_sources(
    session: AsyncSession,
    type_: SourceType,
) -> list[Source]:
    stmt = (
        select(Source)
        .where(
            Source.enabled.is_(True),
            Source.type == type_,
        )
        .order_by(Source.id)
    )

    return list((await session.scalars(stmt)).all())


async def _store(
    session: AsyncSession,
    redis: Redis | None,
    source: Source,
    items: list[NewsItemCreate],
) -> FetchResult:
    """Фильтрует и сохраняет новости одного источника."""

    keywords = list(
        (await session.scalars(select(Keyword.word))).all()
    )

    relevant = filter_news(items, keywords=keywords)
    saved = await save_news(session, redis, relevant)

    logger.info(
        '%s: найдено %d, после фильтра %d, сохранено %d',
        source.name,
        len(items),
        len(relevant),
        saved,
    )

    return FetchResult(
        source=source.name,
        found=len(items),
        saved=saved,
    )


async def collect_source(
    session: AsyncSession,
    redis: Redis | None,
    source: Source,
) -> FetchResult:
    """Разбирает один источник, фильтрует и сохраняет новости."""

    if source.type is SourceType.site:
        items = await parse_site(source)

    elif source.type is SourceType.tg:
        items = await parse_channel(source)

    else:
        raise ValueError(
            f'Неизвестный тип источника: {source.type!r}'
        )

    return await _store(session, redis, source, items)


async def collect_sites(
    session: AsyncSession,
    redis: Redis | None,
) -> list[FetchResult]:
    """Собирает все включённые сайты параллельно."""

    sources = await _enabled_sources(session, SourceType.site)
    semaphore = asyncio.Semaphore(SITE_CONCURRENCY)

    async def parse(source: Source) -> list[NewsItemCreate]:
        async with semaphore:
            return await parse_site(source)

    parsed = await asyncio.gather(
        *(parse(source) for source in sources),
        return_exceptions=True,
    )

    results: list[FetchResult] = []

    for source, items in zip(sources, parsed):
        if isinstance(items, SiteParseException):
            logger.warning(
                'Сайт %s пропущен: %s',
                source.name,
                items,
            )
            continue

        if isinstance(items, BaseException):
            logger.error(
                'Сайт %s: ошибка парсера',
                source.name,
                exc_info=items,
            )
            continue

        results.append(
            await _store(session, redis, source, items)
        )

    return results


async def collect_channels(
    session: AsyncSession,
    redis: Redis | None,
) -> list[FetchResult]:
    """Собирает включённые Telegram-каналы одним подключением клиента."""

    sources = await _enabled_sources(session, SourceType.tg)

    if not sources:
        return []

    try:
        parsed = await parse_channels(sources)

    except TelegramNotConfigured as exc:
        logger.warning(
            'Telegram-каналы пропущены: %s',
            exc,
        )
        return []

    return [
        await _store(
            session,
            redis,
            source,
            parsed.get(source.id, []),
        )
        for source in sources
    ]


# ---------------------------------------------------------------------
# Celery: запуск асинхронных функций
# ---------------------------------------------------------------------

def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Запускает корутину из синхронной Celery-задачи."""

    async def runner() -> T:
        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(runner())


async def _with_resources(
    func: Callable[[AsyncSession, Redis], Awaitable[T]],
) -> T:
    async with SessionLocal() as session, make_redis() as redis:
        return await func(session, redis)


def _dump(results: list[FetchResult]) -> list[dict]:
    return [result.model_dump() for result in results]


RETRY_OPTIONS = dict(
    autoretry_for=RETRY_ON,
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=3,
)


@celery_app.task(name='collect_sites', **RETRY_OPTIONS)
def collect_sites_task() -> list[dict]:
    return _dump(
        run_async(_with_resources(collect_sites))
    )


@celery_app.task(name=TELEGRAM_TASK, **RETRY_OPTIONS)
def collect_channels_task() -> list[dict]:
    return _dump(
        run_async(_with_resources(collect_channels))
    )


@celery_app.task(name='collect_source', **RETRY_OPTIONS)
def collect_source_task(source_id: int) -> dict | None:
    """Собирает один источник."""

    async def job(
        session: AsyncSession,
        redis: Redis,
    ) -> FetchResult | None:
        source = await session.get(Source, source_id)

        if source is None or not source.enabled:
            logger.warning(
                'Источник %s не найден или выключен',
                source_id,
            )
            return None

        return await collect_source(session, redis, source)

    result = run_async(_with_resources(job))

    return result.model_dump() if result else None


def enqueue_source(source: Source):
    """Ставит сбор источника в очередь соответствующего воркера."""

    queue = (
        TELEGRAM_QUEUE
        if source.type is SourceType.tg
        else None
    )

    return collect_source_task.apply_async(
        args=[source.id],
        queue=queue,
    )


@celery_app.task(name='generate-posts', **RETRY_OPTIONS)
def generate_posts_task() -> dict[str, int]:
    """Запускает пакетную генерацию постов."""

    return run_async(
        _with_resources(generate_posts_batch)
    )


@celery_app.task(name='run-pipeline')
def run_pipeline_task() -> None:
    """Сначала собирает новости, затем запускает генерацию."""

    collection = group(
        collect_sites_task.s(),
        collect_channels_task.s(),
    )

    chord(
        collection,
        generate_posts_task.si(),
    ).apply_async()



# ---------------------------------------------------------------------
# Публикация постов в Telegram
# ---------------------------------------------------------------------

async def _publish_one_post(post_id: int) -> dict:
    """Публикует один пост через общий модуль публикации."""

    async with SessionLocal() as session:
        post = await execute_publication(session, post_id)

        return {
            'post_id': post.id,
            'status': post.status.value,
            'telegram_message_id': post.telegram_message_id,
        }


@celery_app.task(name='publish-post')
def publish_post_task(post_id: int) -> dict:
    """Публикует один пост через Telegram-worker."""

    return run_async(_publish_one_post(post_id))


async def _publish_posts_batch() -> dict[str, int]:
    """Публикует подготовленные посты пакетами."""

    async with SessionLocal() as session:
        stmt = (
            select(Post.id)
            .where(
                Post.status == PostStatus.generated,
                Post.content.is_not(None),
                Post.content != '',
            )
            .order_by(Post.id)
            .limit(settings.publish_batch_size)
        )

        post_ids = list(
            (await session.scalars(stmt)).all()
        )

    published = 0
    failed = 0

    for index, post_id in enumerate(post_ids):
        if index > 0:
            await asyncio.sleep(settings.publish_min_interval)

        try:
            await _publish_one_post(post_id)
            published += 1

        except PublicationError as exc:
            failed += 1

            logger.warning(
                'Не удалось опубликовать пост %s: %s',
                post_id,
                exc,
            )

    return {
        'found': len(post_ids),
        'published': published,
        'failed': failed,
    }


@celery_app.task(name='publish-posts', **RETRY_OPTIONS)
def publish_posts_task() -> dict[str, int]:
    """Публикует пакет подготовленных постов."""

    return run_async(_publish_posts_batch())
