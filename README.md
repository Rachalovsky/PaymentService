# Payment Service

Сервис принимает запросы на оплату по HTTP и обрабатывает их **асинхронно**: клиент
сразу получает ответ «платёж принят», а дальнейшая работа идёт в фоне.

**Use case:**

1. Внешняя система вызывает API: сумма, валюта, URL webhook.
2. API атомарно сохраняет платёж (`pending`) и событие в **outbox**, отвечает `202 Accepted`.
3. **Worker** (publisher) забирает outbox и публикует в RabbitMQ — событие не теряется,
   даже если брокер был недоступен в момент шага 2.
4. **Worker** (consumer) читает очередь, имитирует платёжный шлюз (2–5 с, ~90% успех),
   фиксирует статус `succeeded` или `failed` в БД.
5. Consumer отправляет результат на webhook клиента.
6. При ошибках webhook — до трёх повторов с нарастающей паузой.
7. Если повторы исчерпаны — сообщение уходит в **dead letter queue** для ручного разбора.

Повторный запрос с тем же ключом идемпотентности не создаёт второй платёж — это защита
от дублей при сетевых ретраях на стороне клиента.

## Стек

- **Python 3.12**, **Poetry**
- **FastAPI** + **Pydantic v2**
- **SQLAlchemy 2.0** (async) + **PostgreSQL** + **Alembic**
- **RabbitMQ** + **FastStream**
- **httpx** (webhook), **Docker Compose**

## Архитектура

В runtime работают **два независимых сервиса** (в Docker — два контейнера). Оба
подключаются к одной PostgreSQL и одному RabbitMQ, но выполняют разную работу.

### Сервис `api`

Это HTTP-граница системы. Он проверяет API-ключ, валидирует тело запроса и отвечает
клиенту. При создании платежа **не** вызывает шлюз и **не** шлёт webhook — только
атомарно сохраняет запись в таблице `payments` (статус `pending`) и строку в `outbox`.
Клиент получает `202 Accepted` с `payment_id` и может в любой момент запросить текущее
состояние платежа через `GET`. После создания API к статусу платежа больше не
обращается: дальнейший жизненный цикл — зона worker.

### Сервис `worker`

Один процесс, но **две роли**, которые работают параллельно:

1. **Outbox publisher** — периодически читает неопубликованные строки из `outbox` и
   отправляет их в очередь `payments.new`. Если RabbitMQ временно недоступен, запись
   остаётся в БД и будет опубликована на следующем цикле.
2. **Consumer** — читает сообщения из `payments.new`, проводит платёж через эмуляцию
   шлюза, фиксирует `succeeded` / `failed` в БД и вызывает webhook клиента. При
   повторных ошибках доставки webhook делает до трёх попыток с паузой; если не помогло —
   кладёт копию сообщения в `payments.dlq`.

Эмулируется **только** платёжный шлюз (случайная задержка и исход). HTTP, PostgreSQL,
RabbitMQ и реальные HTTP-вызовы webhook работают как в продакшене.

### Очереди RabbitMQ

| Очередь | Назначение |
|---------|------------|
| `payments.new` | Основной поток: события после outbox |
| `payments.dlq` | Сообщения, для которых исчерпаны попытки отправки webhook |

Один exchange `payments`: маршрут `payment.new` → `payments.new`, `payment.dead` →
`payments.dlq`. Отдельной очереди для retry нет — задержки между попытками webhook
выполняются внутри consumer (`RETRY_TTL_MS`).

### Статус `processing` (намеренно)

Кроме `pending`, `succeeded` и `failed` в модели есть **`processing`** — это осознанное
решение, а не лишнее поле.

Обработка в worker идёт **тремя короткими шагами**, без внешних вызовов внутри транзакции:

1. Транзакция: `pending → processing` и блокировка строки (`FOR UPDATE`).
2. **Вне транзакции** — вызов платёжного шлюза (2–5 с; в проде сюда же относится любой
   долгий HTTP к внешней системе).
3. Транзакция: `processing → succeeded` или `failed`.

Так мы **не обращаемся к внешнему сервису, пока открыта транзакция БД**: иначе
соединение занято на секунды, строка залочена, страдает пул и растёт риск дедлоков.
`processing` помечает claim «платёж уже обрабатывается» — повтор из очереди не дергает
шлюз повторно. При сбое шлюза статус откатывается в `pending`, чтобы можно было
обработать сообщение снова.

`GET /payments/{id}` может вернуть `processing`; webhook клиенту уходит только из
финального статуса.

## Структура проекта

```
PaymentService/
├── src/
│   ├── api/                 # вход по HTTP: FastAPI, /payments, /health
│   ├── worker/              # вход из RabbitMQ: outbox → очередь, consumer, DLQ
│   ├── di/                  # сборка сервисов и репозиториев (Depends)
│   ├── services/            # сценарии: создание платежа, outbox, обработка очереди
│   ├── integrations/        # вызовы наружу: мок шлюза, HTTP webhook
│   ├── db/
│   │   ├── models/          # ORM: payments, outbox
│   │   └── repository/      # единственное место с SQL
│   ├── domain/              # enums, DTO, исключения (без фреймворков)
│   └── core/                # config (.env), API key, логирование
├── tests/                   # unit/integration; e2e/ — smoke на compose
├── alembic/                 # миграции БД
└── docker/                  # Dockerfile для api и worker
```

Зависимости идут сверху вниз: `api` / `worker` → `services` → `db/repository` → `db`.
`domain/` и `core/` подключаются отовсюду, но сами не тянут бизнес-слои.

## Быстрый старт (Docker)

**Требования:** Docker и Docker Compose. **Make** необязателен — ниже к каждой команде
дан эквивалент через `docker-compose` (как в `Makefile`). На новых установках Docker
часто работает и `docker compose` (через пробел) — подставьте её при необходимости.

### Поднять стек

```bash
cp .env.example .env
make up-build
```

Сборка образов (`api`, `worker`, `init_db`) и запуск всего стека. Без Make:

```bash
docker-compose up -d --build
```

Если образы уже собраны и код не менялся:

```bash
make up
```

```bash
docker-compose up -d
```

Сервисы:

| Сервис | Порт | Описание |
|--------|------|----------|
| api | 8000 | HTTP API |
| postgres | 5432 | БД `payments` (миграции через `init_db`) |
| rabbitmq | 5672, **15672** (UI) | Брокер + Management UI |

### Проверка

```bash
curl -s http://localhost:8000/health
make ps
```

```bash
docker-compose ps
```

### Остановка

```bash
make down
```

```bash
docker-compose down
```

С удалением вольюмов postgres/rabbitmq:

```bash
make down-v
```

```bash
docker-compose down -v
```

### Пересборка после изменений в коде

```bash
make build
make up
```

```bash
docker-compose build api worker init_db
docker-compose up -d
```

Полный список целей Make: `make help` или раздел [Makefile](#makefile) ниже.

## Примеры API

Ключ API задаётся в `.env` (`API_KEY`, по умолчанию `dev-secret`).  
Заголовок **`X-API-Key`** обязателен для `/api/v1/payments`. `/health` — без авторизации.

### Создание платежа

Подставьте URL приёмника webhook, например с [webhook.site](https://webhook.site) или
`https://httpbin.org/post`:

```bash
export API_KEY=dev-secret
export IDEM_KEY=$(uuidgen)

curl -s -X POST http://localhost:8000/api/v1/payments \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: $IDEM_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "100.00",
    "currency": "RUB",
    "description": "Тестовый платёж",
    "metadata": {"order_id": "42"},
    "webhook_url": "https://httpbin.org/post"
  }' | jq .
```

Ожидаемый ответ: **`202 Accepted`**, `payment_id`, `status: "pending"`, `created_at`.

### Получение платежа

Через несколько секунд (шлюз 2–5 с + outbox ~1 с) статус станет `succeeded` или `failed`:

```bash
export PAYMENT_ID="<uuid из ответа POST>"

curl -s "http://localhost:8000/api/v1/payments/$PAYMENT_ID" \
  -H "X-API-Key: $API_KEY" | jq .
```

### Идемпотентность

Повторите **тот же** `Idempotency-Key` — вернётся тот же `payment_id`:

```bash
curl -s -X POST http://localhost:8000/api/v1/payments \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: $IDEM_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "100.00",
    "currency": "RUB",
    "description": "Тестовый платёж",
    "metadata": {},
    "webhook_url": "https://httpbin.org/post"
  }' | jq .
```

### Проверка DLQ (битый webhook)

Из контейнера `worker` `localhost` — это сам worker, не хост-машина. Для теста DLQ
подойдёт `http://localhost:9999/webhook`:

```bash
curl -s -X POST http://localhost:8000/api/v1/payments \
  -H "X-API-Key: $API_KEY" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "50.00",
    "currency": "USD",
    "description": "DLQ test",
    "metadata": {},
    "webhook_url": "http://localhost:9999/webhook"
  }' | jq .
```

После ~15–30 с (3 retry webhook) сообщение появится в очереди **`payments.dlq`**.

## RabbitMQ Management UI

- URL: http://localhost:15672  
- Логин / пароль: из `.env` — `RABBITMQ_USER` / `RABBITMQ_PASSWORD` (по умолчанию
  `rbmq_user` / `rbmq_secret_password`)

Смотрите очереди **`payments.new`** и **`payments.dlq`**, exchange **`payments`**.

Логи worker (все сервисы — `make logs`):

```bash
make logs
```

Миграции применяются автоматически при `make up-build` (сервис `init_db` в compose).
Повторно вручную: `docker-compose run --rm init_db`.

## Тесты

```bash
make up-deps
make test

make up-build
make test-e2e
```

| Команда | Описание |
|---------|----------|
| `make test` | 28 тестов, без e2e (нужен postgres из `up-deps`) |
| `make test-e2e` | 4 smoke-теста на живом стеке (~30 с) |


## Makefile

| Команда | Описание |
|---------|----------|
| `make help` | Список команд |
| `make up-build` | Собрать образы и поднять весь стек |
| `make up` | Поднять стек без пересборки |
| `make down` | Остановить контейнеры |
| `make down-v` | Остановить и удалить volumes |
| `make up-deps` | Только postgres + rabbitmq |
| `make build` | Пересобрать образы api, worker, init_db |
| `make ps` | Статус контейнеров |
| `make logs` | Логи всех сервисов (follow) |
| `make migrate` | Alembic локально (нужен postgres из `up-deps`) |
| `make worker` | Worker локально (poetry) |
| `make test` | Pytest без e2e |
| `make test-e2e` | Pytest `-m e2e` |
| `make lint` | Ruff check + format |

## Что можно улучшить дальше

Текущая версия закрывает тестовое задание и готова к проверке. Ниже — идеи, как развить
сервис в сторону production: надёжнее обработка, проще эксплуатация, понятнее код.

### Надёжность обработки и доставки

- **Reaper для `processing`**: фоновая задача, которая возвращает «зависшие» платежи
  в `pending`, если worker упал между claim и finalize.
- **Retry webhook через RabbitMQ** (отложенная очередь / TTL): не блокировать consumer
  на `asyncio.sleep`, переживать рестарт процесса и масштабировать воркеры независимо.
- **Таблица `processed_messages`**: фиксировать `message_id` (или пару `payment_id` +
  версия события) после успешной обработки и доставки webhook — явный dedup при
  at-least-once из RabbitMQ, без повторного `POST` на уже закрытый платёж. Сейчас
  опираемся на статусы в `payments` и claim через `processing`; отдельная таблица
  проще для аудита и сложных сценариев повторной доставки.
- **Мониторинг outbox**: алерт, если неопубликованные события копятся дольше N минут.

### Интеграции и масштабирование

- **Реальный адаптер платёжного шлюза** в `integrations/` вместо мока — тот же контракт
  `PaymentGateway`, другая реализация.
- **Outbox publisher в отдельном процессе/контейнере** — масштабировать публикацию
  отдельно от consumer при росте нагрузки.
- **Несколько consumer'ов** `payments.new` с тем же claim на `payments` (уже заложено
  через `FOR UPDATE` и статус `processing`).

