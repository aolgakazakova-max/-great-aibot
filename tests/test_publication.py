
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app.models import PostStatus
from app.telegram import publication
from app.telegram.publisher import (
    PublishError,
    PublishFloodWait,
    PublishUncertainError,
)


class PublicationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = AsyncMock()

        self.post = Mock()
        self.post.id = 1
        self.post.status = PostStatus.generated
        self.post.content = "Тестовый текст публикации"
        self.post.telegram_message_id = None
        self.post.published_at = None
        self.post.error_message = None
        self.post.news = Mock()

        self.session.scalar = AsyncMock(return_value=self.post)

    def publication_settings(self):
        return patch(
            "app.telegram.publication.settings.tg_channel",
            "-100123456789",
        )

    async def test_successful_publication(self):
        with self.publication_settings(), \
                patch(
                    "app.telegram.publication.publish_message",
                    new_callable=AsyncMock,
                    return_value=123,
                ) as send:
            result = await publication.publish_post(self.session, 1)

        self.assertEqual(result.status, PostStatus.published)
        self.assertEqual(result.telegram_message_id, 123)
        self.assertIsNotNone(result.published_at)
        self.assertIsNone(result.error_message)
        self.assertEqual(self.session.commit.await_count, 2)
        send.assert_awaited_once()

    async def test_flood_wait_returns_post_to_generated(self):
        with self.publication_settings(), \
                patch(
                    "app.telegram.publication.publish_message",
                    new_callable=AsyncMock,
                    side_effect=PublishFloodWait(30),
                ):
            with self.assertRaises(publication.PublicationError):
                await publication.publish_post(self.session, 1)

        self.assertEqual(self.post.status, PostStatus.generated)
        self.assertIn("30", self.post.error_message)
        self.assertEqual(self.session.commit.await_count, 2)

    async def test_known_publish_error_marks_post_failed(self):
        with self.publication_settings(), \
                patch(
                    "app.telegram.publication.publish_message",
                    new_callable=AsyncMock,
                    side_effect=PublishError("Ошибка Telegram"),
                ):
            with self.assertRaises(publication.PublicationError):
                await publication.publish_post(self.session, 1)

        self.assertEqual(self.post.status, PostStatus.failed)
        self.assertIn("Ошибка Telegram", self.post.error_message)
        self.assertEqual(self.session.commit.await_count, 2)

    async def test_uncertain_error_keeps_post_publishing(self):
        with self.publication_settings(), \
                patch(
                    "app.telegram.publication.publish_message",
                    new_callable=AsyncMock,
                    side_effect=PublishUncertainError("Нет подтверждения"),
                ):
            with self.assertRaises(publication.PublicationError):
                await publication.publish_post(self.session, 1)

        self.assertEqual(self.post.status, PostStatus.publishing)
        self.assertIn("Нет подтверждения", self.post.error_message)
        self.assertEqual(self.session.commit.await_count, 2)

    async def test_publishing_post_cannot_be_sent_again(self):
        self.post.status = PostStatus.publishing

        with self.publication_settings(), \
                patch(
                    "app.telegram.publication.publish_message",
                    new_callable=AsyncMock,
                ) as send:
            with self.assertRaises(publication.PublicationConflict):
                await publication.publish_post(self.session, 1)

        send.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    async def test_missing_post_raises_not_found(self):
        self.session.scalar = AsyncMock(return_value=None)

        with self.publication_settings(), \
                patch(
                    "app.telegram.publication.publish_message",
                    new_callable=AsyncMock,
                ) as send:
            with self.assertRaises(publication.PublicationNotFound):
                await publication.publish_post(self.session, 999)

        send.assert_not_awaited()

    async def test_empty_content_is_not_published(self):
        self.post.content = "   "

        with self.publication_settings(), \
                patch(
                    "app.telegram.publication.publish_message",
                    new_callable=AsyncMock,
                ) as send:
            with self.assertRaises(publication.PublicationError):
                await publication.publish_post(self.session, 1)

        send.assert_not_awaited()
        self.session.commit.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
