"""Версия офлайн-экспорта: версия формата входит в хэш, а прежние (формат 1) значения не меняются."""
import hashlib

from app.api.mobile import OFFLINE_SCHEMA_VERSION, _digest_version

PLAN, OBJ, NODE, EDGE = ("2026-10-01 10:00:00", 3), ("2026-10-02 11:00:00", 40), (5200, 250), (5300, 260)


def legacy(content_revision: int) -> str:
    """Формула до появления версии формата — расхождение означало бы «обновление» у всех установленных клиентов."""
    raw = "|".join(str(part) for group in (PLAN, OBJ, NODE, EDGE) for part in group)
    if content_revision > 0:
        raw += f"|r{content_revision}"
    return hashlib.md5(raw.encode()).hexdigest()


def test_format_1_is_byte_identical_to_the_legacy_digest():
    for rev in (0, 1, 15):
        assert _digest_version(PLAN, OBJ, NODE, EDGE, rev, schema_version=1) == legacy(rev)
        assert _digest_version(PLAN, OBJ, NODE, EDGE, rev) == legacy(rev)   # значение по умолчанию — формат 1


def test_a_newer_format_changes_the_version_for_every_content_revision():
    for rev in (0, 1, 15):
        old = _digest_version(PLAN, OBJ, NODE, EDGE, rev, schema_version=1)
        new = _digest_version(PLAN, OBJ, NODE, EDGE, rev, schema_version=2)
        assert new != old
        assert new == _digest_version(PLAN, OBJ, NODE, EDGE, rev, schema_version=2)   # детерминирован
    assert _digest_version(PLAN, OBJ, NODE, EDGE, 0, schema_version=2) != _digest_version(PLAN, OBJ, NODE, EDGE, 0, schema_version=3)


def test_empty_structure_also_changes_with_the_format():
    empty = (None, 0)
    assert _digest_version(empty, empty, empty, empty, 0, 1) == "empty"
    assert _digest_version(empty, empty, empty, empty, 4, 1) == "empty-4"
    assert _digest_version(empty, empty, empty, empty, 0, 2) == "empty-s2"
    assert _digest_version(empty, empty, empty, empty, 4, 2) == "empty-4-s2"


def test_current_format_is_at_least_two_so_pre_shaft_downloads_refresh():
    assert OFFLINE_SCHEMA_VERSION >= 2
