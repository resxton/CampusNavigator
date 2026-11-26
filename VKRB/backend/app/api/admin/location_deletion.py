from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_db
from app.services.location_deletion import LocationKind, cleanup_images, delete_scope, load_scope

router = APIRouter(prefix="/admin/locations", tags=["admin-locations"], dependencies=[Depends(get_current_admin)])


class DeleteLocationIn(BaseModel):
    confirmation_token: str = Field(min_length=64, max_length=64)


@router.get("/{kind}/{location_id}/deletion-preview")
def preview_location_deletion(kind: LocationKind, location_id: int, db: Session = Depends(get_db)):
    return load_scope(db, kind, location_id).preview()


@router.delete("/{kind}/{location_id}", status_code=204)
def delete_location(kind: LocationKind, location_id: int, payload: DeleteLocationIn,
                    background: BackgroundTasks, db: Session = Depends(get_db)):
    try:
        keys = delete_scope(db, kind, location_id, payload.confirmation_token)
    except HTTPException:
        db.rollback()
        raise
    except (IntegrityError, OperationalError) as exc:
        db.rollback()
        raise HTTPException(409, detail="Не удалось удалить: данные используются или изменяются. Обновите список и повторите.") from exc
    if keys:
        background.add_task(cleanup_images, db.get_bind().engine, keys)
    return Response(status_code=204)
