"""
Разовое пережатие уже загруженных картинок планов по текущему правилу (app.services.image_service.MAX_DIM).
Трогает только картинки, у которых длинная сторона больше MAX_DIM; меньшие остаются как есть.

Запускается внутри контейнера api (там есть доступ к БД и MinIO, ключи на хост не передаются):

    docker exec -i -w /app vkrb-api-1 python -c "$(cat scripts/reoptimize_plan_images.py)"           # только показать
    docker exec -i -w /app vkrb-api-1 python -c "$(cat scripts/reoptimize_plan_images.py)" --apply   # применить

Порядок для каждого плана безопасный: пережатое сначала записывается в MinIO под ТЕМ ЖЕ ключом, затем обновляется
запись в БД (updated_at и ревизия структуры растут → офлайн-клиенты скачают новую картинку). Старый файл не удаляется
заранее. Координаты не меняются: картинка растягивается на холст, а пропорции сохраняются.
Перед --apply сделайте бэкап: scripts/backup_db.sh.
"""
import io
import sys

from PIL import Image
from sqlalchemy import func

from app.config import settings
from app.db.session import SessionLocal
from app.models import Plan
from app.services.image_service import MAX_DIM, optimize_plan_image
from app.services.minio_service import _client, put_plan_image
from app.services.structure_revision import bump_for_plan

apply = "--apply" in sys.argv
client = _client()
total_before = total_after = changed = 0

with SessionLocal() as db:
    for plan in db.query(Plan).filter(Plan.minio_object_key.isnot(None)).order_by(Plan.id).all():
        resp = client.get_object(settings.minio_bucket, plan.minio_object_key)
        try:
            data = resp.read()
        finally:
            resp.close()
            resp.release_conn()
        try:
            w, h = Image.open(io.BytesIO(data)).size
        except Exception:
            print(f"plan {plan.id:3d}: не картинка, пропускаю")
            continue
        if max(w, h) <= MAX_DIM:
            continue
        out, mime = optimize_plan_image(data, plan.mime_type or "image/png")
        if out is data or len(out) >= len(data):
            print(f"plan {plan.id:3d}: {w}x{h} {len(data)/1e6:.2f} МБ — пережатие не выгоднее, оставляю")
            continue
        nw, nh = Image.open(io.BytesIO(out)).size
        total_before += len(data)
        total_after += len(out)
        changed += 1
        print(f"plan {plan.id:3d}: {w}x{h} {len(data)/1e6:.2f} МБ → {nw}x{nh} {len(out)/1e6:.2f} МБ" + ("" if apply else "   (показ)"))
        if apply:
            put_plan_image(object_key=plan.minio_object_key, content=out, content_type=mime)
            plan.mime_type = mime
            plan.updated_at = func.now()
            bump_for_plan(db, plan.id)
            db.commit()

print(f"\nпланов к пережатию: {changed}; {total_before/1e6:.1f} МБ → {total_after/1e6:.1f} МБ"
      + ("  [ПРИМЕНЕНО]" if apply else "  [ничего не изменено: добавьте --apply]"))
