import asyncio
import logging
import time
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db          # <-- убедитесь, что импорт правильный
from app.db.models import User
from app.services.document import DocumentService, process_document_after_upload
from app.core.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.post("/upload")
async def upload_document(
    workspace_id: int = Form(...),
    document_title: str = Form(...),
    document_type: str = Form(...),
    revision_label: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    print("🔵🔵🔵 ЗАПРОС ПОЛУЧЕН!🔵🔵🔵", flush=True)
    logger.info("📥 Запрос на загрузку: файл=%s", file.filename)

    if not file.filename.endswith(".pdf"):
        print("❌ Не PDF", flush=True)
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    content = await file.read()
    print(f"📄 Файл прочитан, размер: {len(content)} байт", flush=True)

    try:
        doc_service = DocumentService(db)
        revision_id = await doc_service.create_document_revision(
            workspace_id=workspace_id,
            document_title=document_title,
            document_type=document_type,
            revision_label=revision_label,
            file_content=content,
            original_filename=file.filename,
            created_by=current_user.id,
        )
        print(f"✅ Ревизия создана: id={revision_id}", flush=True)

        asyncio.create_task(process_document_after_upload(revision_id))
        print("🚀 Фоновая задача запущена через create_task", flush=True)

        return {
            "revision_id": revision_id,
            "message": "Document uploaded. Processing started in background."
        }
    except Exception as e:
        print(f"❌ Ошибка: {e}", flush=True)
        raise HTTPException(status_code=500, detail=f"Failed to process document: {str(e)}")


@router.get("/ping")
async def ping():
    print("🏓 PING получен!", flush=True)
    return {"message": "pong"}