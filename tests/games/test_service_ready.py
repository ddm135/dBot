import asyncio

from games.service import DataService


async def test_the_first_sync_freezes_the_tables_before_it_lets_the_tasks_go(
    monkeypatch,
):
    service = object.__new__(DataService)
    service.ready = asyncio.Event()

    async def nothing_failed() -> list[str]:
        return []

    service.sync_basic = nothing_failed  # type: ignore[method-assign]
    service.sync_tables = nothing_failed  # type: ignore[method-assign]
    ready_when_frozen: list[bool] = []
    monkeypatch.setattr(
        "games.service.freeze_heap",
        lambda: ready_when_frozen.append(service.ready.is_set()),
    )
    await service.sync_all()
    assert ready_when_frozen == [False]
    assert service.ready.is_set()
