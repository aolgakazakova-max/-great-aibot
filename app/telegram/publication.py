
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Post, PostStatus
from app.telegram.publisher import publish_message
from sqlalchemy.orm import selectinload


class PublicationError(Exception):
    pass


class PublicationNotFound(PublicationError):
    pass


class PublicationConflict(PublicationError):
    pass


async def publish_post(
    session: AsyncSession,
    post_id: int,
) -> Post:
    """Резервирует пост, отправляет его в Telegram и сохраняет результат."""

    if not settings.tg_channel:
        raise PublicationError("TG_CHANNEL не настроен")

    stmt = (
        select(Post)
        .options(selectinload(Post.news))
        .where(Post.id == post_id)
        .with_for_update()
    )

    post = await session.scalar(stmt)

    if post is None:
        raise PublicationNotFound(f"Пост {post_id} не найден")

    if post.status not in (PostStatus.generated, PostStatus.failed):
        raise PublicationConflict(
            f"Пост нельзя опубликовать из статуса {post.status.value}"
        )

    if not post.content or not post.content.strip():
        raise PublicationError("У поста нет текста для публикации")

    post.status = PostStatus.publishing
    post.error_message = None

    await session.flush()

    try:
        message_id = await publish_message(
            channel=settings.tg_channel,
            text=post.content,
        )

        post.telegram_message_id = message_id
        post.published_at = datetime.now(timezone.utc)
        post.status = PostStatus.published

    except Exception as exc:
        post.status = PostStatus.failed
        post.error_message = str(exc)[:4000]

        await session.commit()

        raise PublicationError(
            f"Ошибка публикации в Telegram: {exc}"
        ) from exc

    await session.commit()

    return post
