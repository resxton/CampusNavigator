import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from minio.error import S3Error

from app.api import mobile


def database(plan):
    db = Mock()
    db.query.return_value.filter.return_value.one_or_none.return_value = plan
    return db


def test_stream_uses_internal_storage_and_releases_connection(monkeypatch):
    image = Mock()
    image.stream.return_value = iter([b'png', b'data'])
    open_image = Mock(return_value=image)
    monkeypatch.setattr(mobile, 'open_image', open_image)
    plan = SimpleNamespace(minio_object_key='plans/7/a.png', mime_type='image/png',
                           photo_url='http://192.0.2.1/obsolete')
    response = mobile.get_plan_image(7, database(plan))

    async def read():
        return b''.join([part async for part in response.body_iterator])

    assert asyncio.run(read()) == b'pngdata'
    assert response.media_type == 'image/png'
    assert response.headers['cache-control'] == 'no-store'
    open_image.assert_called_once_with('plans/7/a.png')
    image.close.assert_called_once()
    image.release_conn.assert_called_once()


def test_missing_plan():
    with pytest.raises(HTTPException) as error:
        mobile.get_plan_image(7, database(None))
    assert error.value.status_code == 404


def test_missing_storage_object(monkeypatch):
    monkeypatch.setattr(mobile, 'open_image', Mock(side_effect=S3Error(
        'NoSuchKey', 'missing', 'key', 'request', 'host', None)))
    with pytest.raises(HTTPException) as error:
        mobile.get_plan_image(7, database(SimpleNamespace(minio_object_key='missing')))
    assert error.value.status_code == 404


def test_legacy_image_still_redirects():
    plan = SimpleNamespace(minio_object_key=None, photo_url='https://example.org/old.png')
    response = mobile.get_plan_image(7, database(plan))
    assert response.status_code == 307
    assert response.headers['location'] == plan.photo_url
