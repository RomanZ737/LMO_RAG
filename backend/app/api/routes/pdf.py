"""
PDF routes.

Эндпоинт для получения PDF-файла по ID ревизии.
Отдаёт файл с заголовком inline для встраивания в браузер.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.models import DocumentRevision
from app.db.session import get_db
from app.core.config import settings

router = APIRouter(prefix="/pdf", tags=["PDF"])


@router.get("/{revision_id}")
async def get_pdf(
    revision_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает PDF-файл для указанной ревизии.
    Поддерживает переход на конкретную страницу через якорь #page=N в URL.
    """
    # Получаем ревизию
    stmt = select(DocumentRevision).where(DocumentRevision.id == revision_id)
    result = await db.execute(stmt)
    revision = result.scalar_one_or_none()
    if not revision:
        raise HTTPException(status_code=404, detail="Revision not found")

    # Проверяем существование файла
    pdf_path = settings.STORAGE_ROOT / revision.file_path
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    # Отдаём файл с inline-заголовком, используя параметр filename
    # FastAPI сам закодирует имя файла в UTF-8
    return FileResponse(
        path=pdf_path,
        filename=revision.file_name,
        media_type="application/pdf",
        content_disposition_type="inline",
    )