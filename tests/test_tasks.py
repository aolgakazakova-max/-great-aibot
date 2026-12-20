import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch

from app import tasks
from app.api.schemas import FetchResult, NewsItemCreate
from app.models import Source, SourceType
from app.news_parser.sites import SiteParseException
from app.telegram.bot import TelegramNotConfigured


RU = 'Правительство утвердило новый план развития транспортной инфраструктуры регионов'
EN = 'The government approved a new plan for developing regional transport infrastructure'


def item(item_id: str, text: str, source: str = 'Example') -> NewsItemCreate:
    return NewsItemCreate(
        id=item_id, title=text, url=f'https://example.test/{item_id}', summary=text,
        source=source, published_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
    )


def source(source_id: int, type_: SourceType = SourceType.site) -> Source:
    return Source(id=source_id, type=type_, name=f'S{source_id}',
                  url=f'https://example.test/{source_id}', enabled=True)


class FilterNewsTests(unittest.TestCase):
    def test_keeps_only_allowed_languages(self):
        result = tasks.filter_news([item('1', RU), item('2', EN), item('3', '12345 🔥')],
                                   languages=['ru'], sources=[])
        self.assertEqual([i.id for i in result], ['1'])

    def test_filters_sources_case_insensitive(self):
        result = tasks.filter_news([item('1', RU, 'Lenta'), item('2', RU, 'Other')],
                                   languages=[], sources=['lenta'])
        self.assertEqual([i.id for i in result], ['1'])

    def test_empty_filters_keep_everything(self):
        items = [item('1', RU), item('2', EN)]
        self.assertEqual(tasks.filter_news(items, languages=[], sources=[]), items)

    def test_filters_by_keyword_in_title(self):
        items = [
            item('1', 'Правительство обсуждает новые технологии искусственного интеллекта'),
            item('2', 'Новости о спорте'),
        ]
        result = tasks.filter_news(items, languages=[], sources=[], keywords=['технологии'])
        self.assertEqual([i.id for i in result], ['1'])

    def test_filters_by_keyword_case_insensitive(self):
        items = [item('1', 'Новости об OpenAI')]
        result = tasks.filter_news(items, languages=[], sources=[], keywords=['openai'])
        self.assertEqual([i.id for i in result], ['1'])

    def test_filters_by_keyword_in_raw_text(self):
        news = item('1', 'Обычный заголовок')
        news.raw_text = 'Подробности о Python'
        result = tasks.filter_news([news], languages=[], sources=[], keywords=['python'])
        self.assertEqual([i.id for i in result], ['1'])
class CollectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = AsyncMock()

        scalars_result = Mock()
        scalars_result.all.return_value = []
        self.session.scalars = AsyncMock(return_value=scalars_result)

        patcher = patch.object(tasks, 'save_news', AsyncMock(side_effect=lambda s, r, items: len(items)))
        self.save_news = patcher.start()
        self.addCleanup(patcher.stop)

        patcher = patch.object(tasks, 'filter_news', side_effect=lambda items, **kwargs: items)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_collect_sites_skips_failed_site(self):
        sources = [source(1), source(2)]

        async def parse(src):
            if src.id == 1:
                raise SiteParseException('timeout')
            return [item('a', RU, src.name)]

        with patch.object(tasks, '_enabled_sources', AsyncMock(return_value=sources)), \
                patch.object(tasks, 'parse_site', side_effect=parse):
            results = await tasks.collect_sites(self.session, None)
        self.assertEqual(results, [FetchResult(source='S2', found=1, saved=1)])

    async def test_collect_channels_saves_each_channel(self):
        sources = [source(1, SourceType.tg), source(2, SourceType.tg)]
        parsed = {1: [item('a', RU)], 2: []}
        with patch.object(tasks, '_enabled_sources', AsyncMock(return_value=sources)), \
                patch.object(tasks, 'parse_channels', AsyncMock(return_value=parsed)):
            results = await tasks.collect_channels(self.session, None)
        self.assertEqual([(r.source, r.saved) for r in results], [('S1', 1), ('S2', 0)])

    async def test_collect_channels_without_telegram_config(self):
        with patch.object(tasks, '_enabled_sources', AsyncMock(return_value=[source(1, SourceType.tg)])), \
                patch.object(tasks, 'parse_channels', AsyncMock(side_effect=TelegramNotConfigured('нет'))):
            self.assertEqual(await tasks.collect_channels(self.session, None), [])
        self.save_news.assert_not_awaited()

    async def test_collect_source_dispatches_by_type(self):
        with patch.object(tasks, 'parse_channel', AsyncMock(return_value=[item('a', RU)])) as parse:
            result = await tasks.collect_source(self.session, None, source(7, SourceType.tg))
        parse.assert_awaited_once()
        self.assertEqual(result, FetchResult(source='S7', found=1, saved=1))


class RunAsyncTests(unittest.TestCase):
    def test_returns_result_and_disposes_engine(self):
        async def job():
            return 42

        with patch.object(tasks, 'engine', Mock(dispose=AsyncMock())) as engine:
            self.assertEqual(tasks.run_async(job()), 42)
        engine.dispose.assert_awaited_once()

    def test_disposes_engine_on_error(self):
        async def job():
            raise RuntimeError('boom')

        with patch.object(tasks, 'engine', Mock(dispose=AsyncMock())) as engine:
            with self.assertRaises(RuntimeError):
                tasks.run_async(job())
        engine.dispose.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
