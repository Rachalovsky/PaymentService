from uuid import uuid4

from tests.worker.helpers import (
    TOPIC,
    PublishRecorder,
    assert_all_published,
    count_published,
    count_unpublished,
    run_publish_pending,
    seed_outbox_event,
    seed_outbox_events,
)


class TestOutboxServicePublishPending:
    """Интеграционные тесты OutboxService.publish_pending.

    БД — реальный Postgres (payments_test), отправка в брокер — mock-колбэк publish.
    """

    async def test_empty_outbox_returns_zero(self, session_factory) -> None:
        """Кейс: в таблице outbox нет строк с published_at IS NULL.

        Ожидаем: publish_pending возвращает 0; колбэк publish не вызывается ни разу.
        """
        recorder = PublishRecorder()

        count = await run_publish_pending(
            session_factory=session_factory,
            publish=recorder,
            batch=10,
        )

        assert count == 0
        assert recorder.calls == []

    async def test_publishes_pending_events(
        self,
        session_factory,
        db_sync_url: str,
    ) -> None:
        """Кейс: в outbox два неопубликованных события (topic payment.new).

        Ожидаем: publish_pending возвращает 2; publish вызван дважды с topic payment.new;
        у обоих событий в БД проставлен published_at (статус «отправлено»).
        """
        aggregate_ids = await seed_outbox_events(session_factory, count=2)
        recorder = PublishRecorder()

        count = await run_publish_pending(
            session_factory=session_factory,
            publish=recorder,
            batch=10,
        )

        assert count == 2
        assert len(recorder.calls) == 2
        assert all(topic == TOPIC for _, topic in recorder.calls)
        assert_all_published(db_sync_url, aggregate_ids)

    async def test_respects_batch_limit(
        self,
        session_factory,
        db_sync_url: str,
    ) -> None:
        """Кейс: в outbox три pending-события, batch=2.

        Ожидаем: за один вызов publish_pending обработано ровно 2 события (count=2);
        одно событие остаётся с published_at IS NULL для следующего тика worker.
        """
        await seed_outbox_events(session_factory, count=3)
        recorder = PublishRecorder()

        count = await run_publish_pending(
            session_factory=session_factory,
            publish=recorder,
            batch=2,
        )

        assert count == 2
        assert count_unpublished(db_sync_url) == 1

    async def test_stops_on_publish_failure(
        self,
        session_factory,
        db_sync_url: str,
    ) -> None:
        """Кейс: три pending-события; mock publish падает ConnectionError на втором вызове.

        Ожидаем: успешно опубликовано только первое (count=1, publish вызван 2 раза);
        в БД одна строка с published_at, две без — неотправленные остаются для retry
        на следующем poll без потери уже доставленного события.
        """
        await seed_outbox_events(session_factory, count=3)
        recorder = PublishRecorder(fail_on=2)

        count = await run_publish_pending(
            session_factory=session_factory,
            publish=recorder,
            batch=10,
        )

        assert count == 1
        assert len(recorder.calls) == 2
        assert count_published(db_sync_url) == 1
        assert count_unpublished(db_sync_url) == 2

    async def test_passes_payload_and_topic_to_publish_fn(
        self,
        session_factory,
    ) -> None:
        """Кейс: одно outbox-событие с заданным payload и topic=payment.new.

        Ожидаем: колбэк publish получает те же payload и topic, что хранятся в БД,
        без трансформаций по пути к «брокеру».
        """
        aggregate_id = uuid4()
        payload = {"payment_id": str(aggregate_id), "amount": "10.00"}
        await seed_outbox_event(session_factory, payload=payload)
        recorder = PublishRecorder()

        await run_publish_pending(
            session_factory=session_factory,
            publish=recorder,
            batch=1,
        )

        assert recorder.calls == [(payload, TOPIC)]
