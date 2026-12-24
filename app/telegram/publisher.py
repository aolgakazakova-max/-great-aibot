
import logging

from telethon.errors import (
    FloodWaitError,
    MessageTooLongError,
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


class PublishUncertainError(PublishError):
    """Неизвестно, принял ли Telegram сообщение."""


async def publish_message(channel: str, text: str) -> int:
    """Отправить сообщение в Telegram и вернуть ID сообщения."""

    if len(text) > TELEGRAM_TEXT_LIMIT:
        raise PublishError(
            f"Пост длиннее лимита Telegram: {len(text)} символов"
        )

    client = make_client()

    try:
        # Ошибки на этом этапе означают, что отправка ещё не начиналась.
        try:
            await client.connect()

            if not await client.is_user_authorized():
                raise PublishError("Telethon не авторизован")

            entity = await client.get_entity(int(channel))

        except PublishError:
            raise
        except Exception as exc:
            raise PublishError(
                f"Ошибка до отправки сообщения: {exc}"
            ) from exc

        # После начала отправки результат некоторых ошибок неоднозначен.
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
        except Exception as exc:
            logger.exception("Не удалось подтвердить отправку в Telegram")
            raise PublishUncertainError(
                f"Результат отправки неизвестен: {exc}"
            ) from exc

        return message.id

    finally:
        try:
            await client.disconnect()
        except Exception:
            logger.exception("Ошибка отключения клиента Telegram")
