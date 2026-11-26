import io
import logging
from datetime import timedelta
from urllib.parse import quote

from minio import Minio
from minio.error import S3Error

from app.config import settings

logger = logging.getLogger(__name__)


def _client() -> Minio:
    settings.validate_minio()
    return Minio(
        endpoint=settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )


def _presigned_client() -> Minio:
    """
    Клиент для генерации presigned URL.

    Сконфигурирован с публичным endpoint (localhost:9000), чтобы подпись
    содержала Host: localhost:9000 и браузер мог открыть ссылку.

    Регион получаем заранее через внутренний клиент (minio:9000 доступен
    внутри Docker) и кладём в _region_map публичного клиента — тогда SDK
    не делает сетевой вызов к localhost:9000 из контейнера.
    """
    settings.validate_minio()

    # Получаем регион через внутренний клиент (он доступен внутри Docker)
    try:
        region = _client()._get_region(settings.minio_bucket, None)
    except Exception:
        region = "us-east-1"

    public = Minio(
        endpoint=settings.resolved_minio_public_endpoint(),
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.resolved_minio_public_secure(),
    )
    # Прописываем регион напрямую, чтобы SDK не пытался его определить
    # по сети (localhost:9000 недоступен изнутри контейнера)
    public._region_map[settings.minio_bucket] = region
    return public


def plan_object_key(plan_id: int, filename: str) -> str:
    safe_tail = filename.replace("\\", "_").replace("/", "_")
    return f"plans/{plan_id}/{safe_tail}"


def public_photo_url(object_key: str) -> str:
    """Прямой path-style URL (работает только при публичном чтении bucket)."""
    base = settings.minio_public_base_url.rstrip("/")
    bucket = settings.minio_bucket
    key_path = "/".join(quote(part, safe="") for part in object_key.split("/"))
    return f"{base}/{bucket}/{key_path}"


def presigned_photo_url(object_key: str) -> str | None:
    """Presigned GET URL для приватного bucket."""
    try:
        client = _presigned_client()
        return client.presigned_get_object(
            settings.minio_bucket,
            object_key,
            expires=timedelta(seconds=settings.minio_presign_expires_seconds),
        )
    except Exception:
        logger.exception("presigned_get_object failed for key=%s", object_key)
        return None


def effective_photo_url(saved_url: str | None, object_key: str | None) -> str | None:
    """
    Ссылка для <img src>.
    По умолчанию (публичный bucket): постоянный path-style URL.
    При MINIO_USE_PRESIGNED=true: presigned GET для приватного bucket.
    Без ключа — возвращаем сохранённый photo_url (если был).
    """
    if object_key:
        if settings.minio_use_presigned:
            u = presigned_photo_url(object_key)
            if u:
                return u
        return public_photo_url(object_key)
    return saved_url


def ensure_bucket_exists() -> None:
    client = _client()
    exists = client.bucket_exists(settings.minio_bucket)
    if not exists:
        client.make_bucket(settings.minio_bucket)


def object_exists(object_key: str) -> bool:
    client = _client()
    try:
        client.stat_object(settings.minio_bucket, object_key)
        return True
    except S3Error:
        return False


def entity_object_key(entity_prefix: str, entity_id: int, filename: str) -> str:
    safe_tail = filename.replace("\\", "_").replace("/", "_")
    return f"{entity_prefix}/{entity_id}/{safe_tail}"


def put_plan_image(
    *,
    object_key: str,
    content: bytes,
    content_type: str,
) -> None:
    client = _client()
    ensure_bucket_exists()

    data = io.BytesIO(content)
    length = len(content)
    client.put_object(
        bucket_name=settings.minio_bucket,
        object_name=object_key,
        data=data,
        length=length,
        content_type=content_type,
    )


def delete_object(object_key: str) -> None:
    client = _client()
    if not object_exists(object_key):
        return
    client.remove_object(settings.minio_bucket, object_key)


# Размеры объектов для офлайн-манифеста. Ключ включает токен версии (plan.updated_at),
# поэтому замена картинки автоматически инвалидирует запись; stat делается один раз на версию.
_SIZE_CACHE: dict[tuple[str, str], int] = {}
_SIZE_CACHE_MAX = 2048


def object_size(object_key: str, version_token: str = "") -> int | None:
    """Размер объекта в байтах (stat_object) с кэшем в памяти процесса; None, если MinIO недоступен."""
    cache_key = (object_key, version_token)
    cached = _SIZE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    try:
        size = _client().stat_object(settings.minio_bucket, object_key).size
    except Exception:
        logger.warning("stat_object failed for key=%s", object_key, exc_info=True)
        return None
    if size is None:
        return None
    if len(_SIZE_CACHE) >= _SIZE_CACHE_MAX:
        _SIZE_CACHE.clear()
    _SIZE_CACHE[cache_key] = int(size)
    return int(size)


def open_image(object_key: str):
    """Read through the internal endpoint; the public host is irrelevant."""
    return _client().get_object(settings.minio_bucket, object_key)
