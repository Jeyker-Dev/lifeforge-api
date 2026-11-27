from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.areas.domain import Area, AreaEdit
from app.areas.errors import AreaNotFound, InvalidAreaData
from app.areas.service import AreaService

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


class FakeAreaRepository:
    def __init__(self) -> None:
        self.areas: dict[UUID, Area] = {}

    async def get(self, area_id: UUID) -> Area | None:
        return self.areas.get(area_id)

    async def exists_for_user(self, area_id: UUID, user_id: UUID) -> bool:
        area = self.areas.get(area_id)
        return area is not None and area.user_id == user_id

    async def list_active(self, user_id: UUID) -> list[Area]:
        items = [a for a in self.areas.values() if a.user_id == user_id and a.deleted_at is None]
        return sorted(items, key=lambda a: (a.position, a.id))

    async def get_active(self, area_id: UUID, user_id: UUID) -> Area | None:
        area = self.areas.get(area_id)
        if area is None or area.user_id != user_id or area.deleted_at is not None:
            return None
        return area

    async def save(self, area: Area) -> Area:
        self.areas[area.id] = area
        return area

    async def changed_since(self, user_id: UUID, since: datetime | None) -> list[Area]:
        items = [
            a
            for a in self.areas.values()
            if a.user_id == user_id and (since is None or a.server_updated_at > since)
        ]
        return sorted(items, key=lambda a: (a.server_updated_at, a.id))


async def test_list_active_returns_only_non_deleted_areas_for_user_sorted() -> None:
    alice = uuid4()
    bob = uuid4()
    service = AreaService(areas=FakeAreaRepository(), clock=FakeClock(T0))

    second = uuid4()
    first = uuid4()
    deleted = uuid4()
    bobs = uuid4()

    await service.upsert(
        alice,
        second,
        AreaEdit(name="Carrera", color="#E07A5F", position=2, updated_at=T0, deleted_at=None),
    )
    await service.upsert(
        alice,
        first,
        AreaEdit(name="Salud", color="#81B29A", position=0, updated_at=T0, deleted_at=None),
    )
    await service.upsert(
        alice,
        deleted,
        AreaEdit(name="Borrada", color="#000000", position=1, updated_at=T0, deleted_at=T0),
    )
    await service.upsert(
        bob,
        bobs,
        AreaEdit(name="Bob", color="#111111", position=0, updated_at=T0, deleted_at=None),
    )

    result = await service.list_active(alice)

    assert [a.id for a in result] == [first, second]


async def test_get_active_rejects_missing_deleted_or_foreign_area() -> None:
    alice = uuid4()
    bob = uuid4()
    service = AreaService(areas=FakeAreaRepository(), clock=FakeClock(T0))
    deleted_id = uuid4()
    bobs_id = uuid4()
    await service.upsert(
        alice,
        deleted_id,
        AreaEdit(name="Borrada", color="#000000", position=0, updated_at=T0, deleted_at=T0),
    )
    await service.upsert(
        bob,
        bobs_id,
        AreaEdit(name="Bob", color="#111111", position=0, updated_at=T0, deleted_at=None),
    )

    with pytest.raises(AreaNotFound):
        await service.get_active(alice, uuid4())

    with pytest.raises(AreaNotFound):
        await service.get_active(alice, deleted_id)

    with pytest.raises(AreaNotFound):
        await service.get_active(alice, bobs_id)


async def test_create_appends_last_with_server_uuid_and_clock() -> None:
    alice = uuid4()
    bob = uuid4()
    clock = FakeClock(T0)
    service = AreaService(areas=FakeAreaRepository(), clock=clock)

    await service.upsert(
        bob,
        uuid4(),
        AreaEdit(name="Bob", color="#111111", position=5, updated_at=T0, deleted_at=None),
    )
    await service.upsert(
        alice,
        uuid4(),
        AreaEdit(name="Deleted", color="#000000", position=9, updated_at=T0, deleted_at=T0),
    )

    first = await service.create(alice, name="  Salud  ", color="#E07A5F")
    assert first.user_id == alice
    assert first.name == "Salud"
    assert first.color == "#E07A5F"
    assert first.position == 0
    assert first.updated_at == T0
    assert first.server_updated_at == T0
    assert first.deleted_at is None

    await service.upsert(
        alice,
        uuid4(),
        AreaEdit(name="Carrera", color="#D4A373", position=3, updated_at=T0, deleted_at=None),
    )

    clock.current = T0 + timedelta(minutes=2)
    last = await service.create(alice, name="Finanzas", color="#81B29A")
    assert last.id != first.id
    assert last.position == 4
    assert last.updated_at == clock.current
    assert last.server_updated_at == clock.current


@pytest.mark.parametrize(
    ("name", "color"),
    [
        ("", "#E07A5F"),
        ("   ", "#E07A5F"),
        ("x" * 61, "#E07A5F"),
        ("Salud", "red"),
        ("Salud", "#FFF"),
        ("Salud", "E07A5F"),
        ("Salud", "#GGGGGG"),
        ("Salud", " #E07A5F"),
        ("Salud", "#E07A5F\n"),
    ],
)
async def test_create_validates_name_and_color(name: str, color: str) -> None:
    alice = uuid4()
    service = AreaService(areas=FakeAreaRepository(), clock=FakeClock(T0))

    with pytest.raises(InvalidAreaData):
        await service.create(alice, name=name, color=color)


async def test_update_partially_updates_active_area_and_rejects_foreign_or_invalid() -> None:
    alice = uuid4()
    bob = uuid4()
    clock = FakeClock(T0)
    service = AreaService(areas=FakeAreaRepository(), clock=clock)
    area = await service.create(alice, name="Salud", color="#E07A5F")

    clock.current = T0 + timedelta(minutes=1)
    renamed = await service.update(alice, area.id, name="  Salud física  ")
    assert renamed.name == "Salud física"
    assert renamed.color == "#E07A5F"
    assert renamed.position == 0
    assert renamed.updated_at == clock.current
    assert renamed.server_updated_at == clock.current

    clock.current = T0 + timedelta(minutes=2)
    recolored = await service.update(alice, area.id, color="#81B29A")
    assert recolored.name == "Salud física"
    assert recolored.color == "#81B29A"
    assert recolored.position == 0
    assert recolored.updated_at == clock.current
    assert recolored.server_updated_at == clock.current

    with pytest.raises(InvalidAreaData):
        await service.update(alice, area.id, name="   ")
    with pytest.raises(InvalidAreaData):
        await service.update(alice, area.id, name="x" * 61)
    with pytest.raises(InvalidAreaData):
        await service.update(alice, area.id, color="invalid")

    with pytest.raises(AreaNotFound):
        await service.update(bob, area.id, name="Hijacked")
    with pytest.raises(AreaNotFound):
        await service.update(alice, uuid4(), name="Missing")
