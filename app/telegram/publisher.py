
from app.telegram.bot import make_client


async def publish_message(
    channel: str,
    text: str,
) -> int:
    """Отправить сообщение в Telegram-канал и вернуть ID сообщения."""

    client = make_client()

    await client.connect()

    try:
        if not await client.is_user_authorized():
            raise RuntimeError("Telethon не авторизован")

        entity = await client.get_entity(int(channel))

        message = await client.send_message(
            entity=entity,
            message=text,
            parse_mode=None,
            link_preview=False,
        )

        return message.id

    finally:
        await client.disconnect()
