
from app.models import NewsItem


def generate_post(news: NewsItem) -> str:
    """Создать тестовый Telegram-пост на основе новости."""

    title = news.title
    summary = news.summary
    source = news.source
    url = news.url

    content = (
        f"📰 **{title}**\n\n"
        f"{summary}\n\n"
        f"Источник: {source}"
    )

    if url:
        content += f"\n\nПодробнее: {url}"

    return content
