import logging

from telethon.errors import (
    FloodWaitError,
    MessageTooLongError,
    RPCError,
)

from app.telegram.bot import make_client


logger = logging.getLogger(__name__)

TELEGRAM_TEXT_LIMIT = 4096


class PublishError(Exception):
    """Ошибка публикации."""


class PublishFloodWait(PublishError):
    """Telegram временно ограничил отправку."""

    def __init__(self, seconds: int):
        super().__init__(
            f"Telegram FloodWait: подождать {seconds} секунд"
        )
        self.seconds = seconds


async def publish_message(channel: str, text: str) -> int:
    """Отправить сообщение в Telegram и вернуть ID сообщения."""

    if len(text) > TELEGRAM_TEXT_LIMIT:
        raise PublishError(
            f"Пост длиннее лимита Telegram: {len(text)} символов"
        )

    client = make_client()
    await client.connect()

    try:
        if not await client.is_user_authorized():
            raise PublishError("Telethon не авторизован")

        entity = await client.get_entity(int(channel))

        try:
            message = await client.send_message(
                entity=entity,
                message=text,
                parse_mode=None,
                link_preview=False,
            )
        except FloodWaitError as exc:
            raise PublishFloodWait(exc.seconds) from exc
        except MessageTooLongError as exc:
            raise PublishError(
                "Telegram отклонил слишком длинное сообщение"
            ) from exc
        except RPCError as exc:
            logger.exception("Ошибка Telegram при публикации")
            raise PublishError(f"Ошибка Telegram: {exc}") from exc

        return message.id

    finally:
        await client.disconnect()
