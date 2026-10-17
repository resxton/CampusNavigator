"""
Архив бакета MinIO (картинки планов) через уже настроенный клиент внутри контейнера api — без новых образов и
без передачи ключей на хост. Запускается скриптами из scripts/, а не руками:

    docker exec -i -w /app vkrb-api-1 python -c "$(cat scripts/minio_archive.py)" dump            > minio.tar.gz
    docker exec -i -w /app vkrb-api-1 python -c "$(cat scripts/minio_archive.py)" restore BUCKET < minio.tar.gz

(код передаётся через -c, потому что stdin занят архивом). Бакет для restore указывается ВСЕГДА явно: по умолчанию
в боевой бакет ничего не пишется.

В конце архива лежит `_manifest.json`: для каждого объекта размер, etag (md5 для не-multipart) и md5 содержимого —
по нему проверяется целостность без обращения к MinIO.
В stderr — итоговая строка JSON {"objects": N, "bytes": B}.
"""
import hashlib
import io
import json
import sys
import tarfile

from app.config import settings
from app.services.minio_service import _client

MANIFEST = "_manifest.json"


def dump() -> None:
    client = _client()
    manifest: dict[str, dict] = {}
    total = 0
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as tar:
        for obj in client.list_objects(settings.minio_bucket, recursive=True):
            resp = client.get_object(settings.minio_bucket, obj.object_name)
            try:
                data = resp.read()
            finally:
                resp.close()
                resp.release_conn()
            info = tarfile.TarInfo(obj.object_name)
            info.size = len(data)
            info.mtime = int(obj.last_modified.timestamp()) if obj.last_modified else 0
            tar.addfile(info, io.BytesIO(data))
            manifest[obj.object_name] = {
                "size": len(data),
                "etag": (obj.etag or "").strip('"'),
                "md5": hashlib.md5(data).hexdigest(),
            }
            total += len(data)
        blob = json.dumps({"bucket": settings.minio_bucket, "objects": manifest}, ensure_ascii=False).encode()
        info = tarfile.TarInfo(MANIFEST)
        info.size = len(blob)
        tar.addfile(info, io.BytesIO(blob))
    print(json.dumps({"objects": len(manifest), "bytes": total}), file=sys.stderr)


def restore(bucket: str) -> None:
    client = _client()
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    count = 0
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as tar:
        for member in tar:
            if not member.isfile() or member.name == MANIFEST:
                continue
            data = tar.extractfile(member).read()
            client.put_object(bucket, member.name, io.BytesIO(data), len(data))
            count += 1
    print(json.dumps({"restored": count, "bucket": bucket}), file=sys.stderr)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "dump":
        dump()
    elif mode == "restore" and len(sys.argv) > 2:
        restore(sys.argv[2])
    else:
        sys.exit("usage: minio_archive.py dump | restore BUCKET")
