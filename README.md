# AI Bot — генератор новостных постов для Telegram

## 1. Описание проекта

AI Bot — приложение для автоматического сбора новостей с веб-сайтов и публичных Telegram-каналов, фильтрации, генерации публикаций с помощью OpenAI и отправки постов в Telegram.

## 2. Основные возможности

- Сбор новостей с сайтов через RSS.
- Сбор сообщений из публичных Telegram-каналов с помощью Telethon.
- Фильтрация новостей по языку и источникам.
- Удаление дубликатов.
- Генерация коротких Telegram-постов с помощью OpenAI.
- Публикация постов в Telegram.
- Обработка ошибок публикации.
- Управление источниками и ключевыми словами через API.
- Хранение новостей, постов и статусов в PostgreSQL.
- Автоматический запуск задач через Celery Beat.

## 3. Используемые технологии

- Python
- FastAPI
- SQLAlchemy
- PostgreSQL
- Alembic
- Celery
- RabbitMQ
- Redis
- Telethon
- OpenAI API
- Docker и Docker Compose
- Pytest

## 4. Архитектура проекта

Основной процесс работы:

1. Celery Beat запускает сбор новостей по расписанию.
2. Celery Worker получает задачи на сбор и обработку данных.
3. Новости собираются с сайтов и Telegram-каналов.
4. Выполняется фильтрация и удаление дубликатов.
5. OpenAI генерирует текст публикации.
6. Подготовленные посты отправляются в Telegram через Telethon.
7. Результаты и статусы сохраняются в PostgreSQL.

## 5. Настройка проекта

Клонировать репозиторий:

```bash
git clone https://github.com/aolgakazakova-max/-great-aibot.git aibot
cd aibot
```

Создать файл `.env` на основе примера:

```powershell
Copy-Item .env.example .env
```

Заполнить `.env` необходимыми параметрами.

### Основные переменные окружения

**База данных и сервисы:**
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `POSTGRES_DB`
- `RABBITMQ_USER`
- `RABBITMQ_PASSWORD`

**OpenAI:**
- `OPENAI_API_KEY`
- `OPENAI_MODEL`

**Telegram:**
- `TG_API_ID`
- `TG_API_HASH`
- `TG_SESSION`

**Сбор и фильтрация:**
- `PARSE_LIMIT`
- `PARSE_SINCE_HOURS`
- `FILTER_LANGUAGES`
- `FILTER_SOURCES`
- `COLLECT_INTERVAL_MINUTES`

Секретные ключи и пароли нельзя публиковать в GitHub. Файл `.env` не должен попадать в репозиторий.

## 6. Запуск через Docker

Для запуска необходим установленный Docker Desktop.

Собрать образы и запустить сервисы:

```powershell
docker compose up --build -d
```

Проверить состояние контейнеров:

```powershell
docker compose ps
```

Посмотреть логи:

```powershell
docker compose logs -f
```

При запуске API автоматически выполняются миграции базы данных Alembic.

## 7. Доступ к приложению

После запуска доступны:

- API: http://localhost:8000/
- Swagger UI: http://localhost:8000/docs
- OpenAPI JSON: http://localhost:8000/openapi.json
- RabbitMQ Management: http://localhost:15672/

## 8. Основные API-эндпоинты

| Метод | Эндпоинт | Назначение |
|---|---|---|
| GET | `/api/sources/` | Получить источники |
| POST | `/api/sources/` | Добавить источник |
| GET | `/api/sources/{source_id}` | Получить источник |
| PATCH | `/api/sources/{source_id}` | Изменить источник |
| DELETE | `/api/sources/{source_id}` | Удалить источник |
| GET | `/api/keywords/` | Получить ключевые слова |
| POST | `/api/keywords/` | Добавить ключевое слово |
| GET | `/api/keywords/{keyword_id}` | Получить ключевое слово |
| PATCH | `/api/keywords/{keyword_id}` | Изменить ключевое слово |
| DELETE | `/api/keywords/{keyword_id}` | Удалить ключевое слово |
| GET | `/api/posts/` | Получить посты |
| GET | `/api/posts/{post_id}` | Получить пост |
| PATCH | `/api/posts/{post_id}` | Изменить пост |
| DELETE | `/api/posts/{post_id}` | Удалить пост |
| POST | `/api/posts/{post_id}/generate` | Сгенерировать текст поста |
| POST | `/api/posts/{post_id}/publish` | Опубликовать пост |
| POST | `/api/pipeline-run` | Запустить конвейер обработки |
| GET | `/api/tasks/{task_id}` | Получить статус задачи |
| GET | `/api/filters` | Получить настройки фильтрации |

Полная документация API доступна через Swagger UI.

## 9. Запуск тестов

В активированном виртуальном окружении:

```powershell
pytest -q
```

## 10. Остановка проекта

Остановить контейнеры:

```powershell
docker compose down
```

Данные PostgreSQL сохраняются в Docker volume `pg_data`.

---

**Проект:** AI Bot
**Назначение:** автоматический сбор, обработка и публикация новостей в Telegram.
